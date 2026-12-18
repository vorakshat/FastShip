from sqlalchemy.exc import IntegrityError
from sqlmodel import any_, select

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
        statement = select(DeliveryPartner).where(
            zipcode == any_(DeliveryPartner.serviceable_zip_codes)
        )
        if for_update:
            statement = statement.order_by(DeliveryPartner.id).with_for_update()

        return list((await self.session.scalars(statement)).all())

    async def assign_shipment(self, shipment: Shipment):
        eligible_partners = await self.get_partners_by_zipcode(
            shipment.destination,
            for_update=True,
        )

        for partner in eligible_partners:
            if partner.current_handling_capacity > 0:
                partner.shipments.append(shipment)
                return partner

        raise (
            DeliveryPartnerCapacityExceeded()
            if eligible_partners
            else DeliveryPartnerNotAvailable()
        )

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