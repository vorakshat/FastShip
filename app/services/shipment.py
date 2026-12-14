from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas.shipment import ShipmentCreate, ShipmentUpdate
from app.core.exceptions import ClientNotAuthorized, EntityNotFound
from app.database.models import (
    DeliveryPartner,
    Review,
    Seller,
    Shipment,
    ShipmentStatus,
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

    async def get(self, id: UUID) -> Shipment:
        shipment = await self._get(id)

        if shipment is None:
            raise EntityNotFound()
        return shipment

    async def get_for_seller(self, id: UUID, seller: Seller) -> Shipment:
        shipment = await self.get(id)
        if shipment.seller_id != seller.id:
            raise ClientNotAuthorized()
        return shipment

    async def add(self, shipment: ShipmentCreate, seller: Seller) -> Shipment:
        if seller.zip_code is None:
            raise ValueError("Seller must set a zip_code before creating a shipment")

        new_shipment = Shipment(
            **shipment.model_dump(),
            # status=ShipmentStatus.placed,
            estimated_delivery=datetime.now() + timedelta(days=3),  # noqa: DTZ005
            seller_id=seller.id,
            # seller=seller will work as well
        )

        # Find an eligible delivery partner and link their foreign key
        partner = await self.partner_service.assign_shipment(new_shipment)
        new_shipment.delivery_partner_id = partner.id

        # Persist the shipment row in PostgreSQ
        shipment_ =  await self._add(new_shipment)

        # Attach already-loaded instances so _notify() doesn't trigger a lazy load
        shipment_.seller = seller
        shipment_.delivery_partner = partner

        # Persist the initial ShipmentEvent row (linked via shipment_id)
        event = await self.event_service.add(
            shipment=shipment_,
            location=seller.zip_code,
            status=ShipmentStatus.placed,
            description=f"assigned to {partner.name}"
        )
        
        # Re-fetch the shipment with all relationships eagerly loaded
        return await self._get(shipment_.id)
    
    async def update(self, id: UUID, shipment_update: ShipmentUpdate, partner: DeliveryPartner) -> Shipment:
        shipment = await self.get(id)

        #Validate logged in partner with the assigned partner
        if shipment.delivery_partner_id != partner.id:
            raise ClientNotAuthorized()

        if shipment_update.status == ShipmentStatus.delivered:
            code = await get_shipment_verification_code(shipment.id)
            if code is None or code != shipment_update.verification_code:
                raise ClientNotAuthorized()            
            await delete_shipment_verification_code(shipment.id)

        updates = shipment_update.model_dump(
            exclude_none=True,
            exclude={"verification_code"}
        )

        if shipment_update.estimated_delivery:
            shipment.estimated_delivery = shipment_update.estimated_delivery

        if len(updates) > 0 and not shipment_update.estimated_delivery:
            await self.event_service.add(
                shipment=shipment,
                **updates
            )
        
        return await self._update(shipment.sqlmodel_update(shipment))

    async def delete(self, id: UUID):
        await delete_shipment_verification_code(shipment.id)
        await self._delete(await self.get(id))

    async def cancel(self, id: UUID, seller: Seller):
        shipment = await self.get_for_seller(id, seller)

        if shipment.status in {ShipmentStatus.delivered, ShipmentStatus.cancelled}:
            raise ClientNotAuthorized()  # or InvalidShipmentState(400/409)
        
        latest_event = await self.event_service.get_latest_event(shipment)
        location = (
            latest_event.location
            if latest_event is not None
            else (seller.zip_code if seller.zip_code is not None else shipment.destination)
        )

        event = await self.event_service.add(
            shipment=shipment,
            location=location,
            status=ShipmentStatus.cancelled
        )

        await delete_shipment_verification_code(shipment.id)
        shipment.timeline.append(event)
        return shipment

    async def rate(self, token: str, rating: int, comment: str | None):
        token_data = decode_url_safe_token(token=token, salt="shipment-review")

        if not token_data:
            raise ClientNotAuthorized()

        shipment = await self.get(UUID(token_data["id"]))

        new_review = Review(
            rating=rating,
            comment=comment if comment else None,
            shipment_id=shipment.id
        )

        self.session.add(new_review)
        await self.session.commit()

    async def add_tag(self, id: UUID, tag_name: TagName):
        shipment = await self.get(id)
        shipment.tags.append(await tag_name.tag(self.session))

        return await self._update(shipment)

    async def remove_tag(self, id: UUID, tag_name: TagName):
        shipment = await self.get(id)
        try:
            shipment.tags.remove(await tag_name.tag(self.session))
        except ValueError:
            raise EntityNotFound()

        return await self._update(shipment)