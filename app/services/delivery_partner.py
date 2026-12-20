from uuid import UUID

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import noload
from sqlmodel import select

from app.api.schemas.delivery_partner import (
    DeliveryPartnerCreate,
    DeliveryPartnerUpdate,
)
from app.core.exceptions import (
    DeliveryPartnerCapacityExceeded,
    DeliveryPartnerNotAvailable,
    EmailAlreadyExists,
    NothingToUpdate,
)
from app.database.models import DeliveryPartner, Shipment

from .user import UserService


class DeliveryPartnerService(UserService[DeliveryPartner]):
    def __init__(self, session):
        super().__init__(DeliveryPartner, session)

    async def add(self, delivery_partner: DeliveryPartnerCreate):
        return await self._add_user(
            delivery_partner.model_dump(),
            router_prefix="partner",
        )

    async def get_partners_by_zipcode(
        self,
        zipcode: int,
        for_update: bool = False,
    ) -> list[DeliveryPartner]:
        statement = (
            select(DeliveryPartner)
            .where(DeliveryPartner.serviceable_zip_codes.contains([zipcode]))
            .options(noload(DeliveryPartner.shipments))
        )
        if for_update:
            statement = statement.order_by(DeliveryPartner.id).with_for_update()

        return list((await self.session.scalars(statement)).all())

    async def assign_shipment(self, shipment: Shipment) -> DeliveryPartner:
        candidate_ids_stmt = (
            select(DeliveryPartner.id)
            .where(
                DeliveryPartner.serviceable_zip_codes.contains([shipment.destination]),
                DeliveryPartner.active_shipment_count < DeliveryPartner.max_handling_capacity,
            )
            .order_by(DeliveryPartner.active_shipment_count, DeliveryPartner.id)
        )
        candidate_ids = list((await self.session.scalars(candidate_ids_stmt)).all())

        for partner_id in candidate_ids:
            claim_stmt = (
                update(DeliveryPartner)
                .where(
                    DeliveryPartner.id == partner_id,
                    DeliveryPartner.active_shipment_count
                    < DeliveryPartner.max_handling_capacity,
                )
                .values(active_shipment_count=DeliveryPartner.active_shipment_count + 1)
                .returning(DeliveryPartner)
                .options(noload(DeliveryPartner.shipments))
                .execution_options(
                    populate_existing=True,
                    synchronize_session=False,
                )
            )
            partner = await self.session.scalar(claim_stmt)
            if partner is not None:
                return partner

        has_partner_in_zip = await self.session.scalar(
            select(DeliveryPartner.id)
            .where(DeliveryPartner.serviceable_zip_codes.contains([shipment.destination]))
            .limit(1)
        )
        raise (
            DeliveryPartnerCapacityExceeded()
            if has_partner_in_zip is not None
            else DeliveryPartnerNotAvailable()
        )

    async def decrement_active_shipments(self, partner_id: UUID) -> None:
        statement = (
            update(DeliveryPartner)
            .where(
                DeliveryPartner.id == partner_id,
                DeliveryPartner.active_shipment_count > 0,
            )
            .values(active_shipment_count=DeliveryPartner.active_shipment_count - 1)
            .returning(DeliveryPartner)
            .options(noload(DeliveryPartner.shipments))
            .execution_options(
                populate_existing=True,
                synchronize_session=False,
            )
        )
        await self.session.scalar(statement)

    async def update_profile(
        self,
        partner: DeliveryPartner,
        partner_update: DeliveryPartnerUpdate,
    ) -> DeliveryPartner:
        updates = partner_update.model_dump(exclude_none=True)

        new_email = updates.get("email")
        email_changed = False

        if new_email is not None:
            if new_email == partner.email:
                updates.pop("email")
            else:
                existing = await self.session.scalar(
                    select(DeliveryPartner).where(DeliveryPartner.email == new_email)
                )
                if existing:
                    raise EmailAlreadyExists()

                updates["email_verified"] = False
                email_changed = True

        if not updates:
            raise NothingToUpdate()

        partner.sqlmodel_update(updates)

        try:
            updated_partner = await self._update(partner)
        except IntegrityError:
            await self.session.rollback()
            raise EmailAlreadyExists()

        if email_changed:
            await self._send_verification_email(updated_partner, router_prefix="partner")

        return updated_partner

    async def update(self, partner: DeliveryPartner):
        return await self._update(partner)

    async def token(self, email, password) -> str:
        return await self._generate_token(email, password)