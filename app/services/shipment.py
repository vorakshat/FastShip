from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import select

from app.api.schemas.shipment import ShipmentCreate, ShipmentUpdate
from app.core.exceptions import (
    ClientNotAuthorized,
    EntityNotFound,
    InvalidShipmentState,
    NothingToUpdate,
    SellerZipCodeRequired,
)
from app.database.models import (
    DeliveryPartner,
    Review,
    Seller,
    Shipment,
    ShipmentStatus,
    ShipmentTag,
    Tag,
    TagName,
)
from app.database.redis import (
    delete_shipment_verification_code,
    get_shipment_verification_code
)
from app.services.shipment_event import ShipmentEventService
from app.utils import decode_url_safe_token

from .base import BaseService
from .delivery_partner import DeliveryPartnerService


class ShipmentService(BaseService[Shipment]):
    def __init__(
        self,
        session: AsyncSession,
        partner_service: DeliveryPartnerService,
        event_service: ShipmentEventService
    ):
        super().__init__(Shipment, session)
        self.partner_service = partner_service
        self.event_service = event_service

    async def _get_for_update(self, id: UUID) -> Shipment:
        statement = (
            select(Shipment)
            .where(Shipment.id == id)
            .options(
                selectinload(Shipment.timeline),
                selectinload(Shipment.seller),
                selectinload(Shipment.delivery_partner),
            )
            .with_for_update()
        )
        shipment = await self.session.scalar(statement)
        if shipment is None:
            raise EntityNotFound()
        return shipment

    async def get_for_seller(self, id: UUID, seller: Seller) -> Shipment:
        shipment = await self.get(id)
        if shipment.seller_id != seller.id:
            raise ClientNotAuthorized()
        return shipment

    async def get_by_tag_for_seller(self, tag_name: TagName, seller: Seller) -> list[Shipment]:
        statement = (
            select(Shipment)
            .join(ShipmentTag, Shipment.id == ShipmentTag.shipment_id)
            .join(Tag, Tag.id == ShipmentTag.tag_id)
            .where(Tag.name == tag_name, Shipment.seller_id == seller.id)
            .options(
                selectinload(Shipment.timeline),
                selectinload(Shipment.tags),
                selectinload(Shipment.delivery_partner),
            )
        )
        return list((await self.session.scalars(statement)).all())

    # Overriding the get function 
    async def get(self, id: UUID) -> Shipment:
        statement = (
            select(Shipment)
            .where(Shipment.id == id)
            .options(
                selectinload(Shipment.timeline),
                selectinload(Shipment.tags),
                selectinload(Shipment.seller),
                selectinload(Shipment.delivery_partner),
                selectinload(Shipment.review),
            )
            .execution_options(populate_existing=True)
        )
        shipment = await self.session.scalar(statement)
        if shipment is None:
            raise EntityNotFound()
        return shipment

    async def add(self, shipment: ShipmentCreate, seller: Seller) -> Shipment:
        if seller.zip_code is None:
            raise SellerZipCodeRequired()

        new_shipment = Shipment(
            **shipment.model_dump(),
            estimated_delivery=datetime.now() + timedelta(days=3),  # noqa: DTZ005
            seller_id=seller.id,
        )

        # Find an eligible delivery partner and link their foreign key
        partner = await self.partner_service.assign_shipment(new_shipment)
        new_shipment.delivery_partner_id = partner.id

        # Persist Shipment and its initial ShipmentEvent in a single atomic transaction
        self.session.add(new_shipment)
        await self.session.flush()

        await self.event_service.add(
            shipment=new_shipment,
            location=seller.zip_code,
            status=ShipmentStatus.placed,
            description=f"assigned to {partner.name}",
            commit=False,
        )

        await self.session.commit()
        created_shipment = await self.get(new_shipment.id)

        await self.event_service._notify(created_shipment, ShipmentStatus.placed)
        return created_shipment

    async def update(self, id: UUID, shipment_update: ShipmentUpdate, partner: DeliveryPartner) -> Shipment:
        shipment = await self._get_for_update(id)

        # Validate logged in partner with the assigned partner
        if shipment.delivery_partner_id != partner.id:
            raise ClientNotAuthorized()

        if shipment.status in {ShipmentStatus.delivered, ShipmentStatus.cancelled}:
            raise InvalidShipmentState()

        delivered = shipment_update.status == ShipmentStatus.delivered
        if delivered:
            code = await get_shipment_verification_code(shipment.id)
            if code is None or code != shipment_update.verification_code:
                raise ClientNotAuthorized()

        event_updates = shipment_update.model_dump(
            exclude_none=True,
            exclude={"verification_code", "estimated_delivery"},
        )

        if not event_updates and shipment_update.estimated_delivery is None:
            raise NothingToUpdate()

        if shipment_update.estimated_delivery is not None:
            shipment.estimated_delivery = shipment_update.estimated_delivery

        if event_updates:
            await self.event_service.add(
                shipment=shipment,
                **event_updates,
                commit=False,
            )

        if delivered:
            await self.partner_service.decrement_active_shipments(
                shipment.delivery_partner_id
            )

        updated_shipment = await self._update(shipment)
        reloaded_shipment = await self.get(updated_shipment.id)

        if delivered:
            await delete_shipment_verification_code(reloaded_shipment.id)

        if event_updates and reloaded_shipment.status is not None:
            await self.event_service._notify(reloaded_shipment, reloaded_shipment.status)

        return reloaded_shipment

    async def delete(self, id: UUID, seller: Seller) -> None:
        shipment = await self._get_for_update(id)
        if shipment.seller_id != seller.id:
            raise ClientNotAuthorized()

        shipment_id = shipment.id
        is_active = shipment.status not in {
            ShipmentStatus.delivered,
            ShipmentStatus.cancelled,
        }
        if is_active:
            await self.partner_service.decrement_active_shipments(
                shipment.delivery_partner_id
            )

        await self._delete(shipment)
        await delete_shipment_verification_code(shipment_id)

    async def cancel(self, id: UUID, seller: Seller) -> Shipment:
        shipment = await self._get_for_update(id)
        if shipment.seller_id != seller.id:
            raise ClientNotAuthorized()

        if shipment.status in {ShipmentStatus.delivered, ShipmentStatus.cancelled}:
            raise InvalidShipmentState()

        latest_event = await self.event_service.get_latest_event(shipment)
        location = (
            latest_event.location
            if latest_event is not None
            else (seller.zip_code if seller.zip_code is not None else shipment.destination)
        )

        await self.event_service.add(
            shipment=shipment,
            location=location,
            status=ShipmentStatus.cancelled,
            commit=False,
        )
        await self.partner_service.decrement_active_shipments(
            shipment.delivery_partner_id
        )

        await self.session.commit()
        await delete_shipment_verification_code(shipment.id)

        cancelled_shipment = await self.get(shipment.id)
        await self.event_service._notify(cancelled_shipment, ShipmentStatus.cancelled)
        return cancelled_shipment

    async def rate(self, token: str, rating: int, comment: str | None) -> None:
        token_data = decode_url_safe_token(token=token, salt="shipment-review")

        if not token_data:
            raise ClientNotAuthorized()

        shipment = await self.get(UUID(token_data["id"]))

        existing_review = await self.session.scalar(
            select(Review).where(Review.shipment_id == shipment.id)
        )
        if existing_review is not None:
            raise InvalidShipmentState()

        new_review = Review(
            rating=rating,
            comment=comment if comment else None,
            shipment_id=shipment.id,
        )

        self.session.add(new_review)
        await self.session.commit()

    async def add_tag(self, id: UUID, tag_name: TagName, seller: Seller) -> Shipment:
        shipment = await self.get_for_seller(id, seller)
        tag = await tag_name.tag(self.session)
        if all(existing.id != tag.id for existing in shipment.tags):
            shipment.tags.append(tag)
            await self._update(shipment)
            return await self.get(shipment.id)
        return shipment

    async def remove_tag(self, id: UUID, tag_name: TagName, seller: Seller) -> Shipment:
        shipment = await self.get_for_seller(id, seller)
        tag = await tag_name.tag(self.session)
        try:
            shipment.tags.remove(tag)
        except ValueError:
            raise EntityNotFound()

        await self._update(shipment)
        return await self.get(shipment.id)