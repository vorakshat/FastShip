from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4

from pydantic import EmailStr
from sqlalchemy import INTEGER, CheckConstraint, Index
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import Column, Field, Relationship, SQLModel, select


class TagName(str, Enum):   # Enum as strings representing tags
    EXPRESS = "express"
    STANDARD = "standard"
    FRAGILE = "fragile"
    HEAVY = "heavy"
    INTERNATIONAL = "international"
    DOMESTIC = "domestic"
    TEMPERATURE_CONTROLLED = "temperature_controlled"
    GIFT = "gift"
    RETURN = "return"
    DOCUMENTS = "documents"

    async def tag(self, session: AsyncSession) -> "Tag":
        tag = await session.scalar(
            select(Tag).where(Tag.name == self)
        )
        if tag is None:
            raise ValueError(f"Tag '{self.value}' not found in database")
        return tag

class ShipmentStatus(str, Enum):    # Enum as strings, can be excessed as ShipmentStatus.placed, not a database table
    placed = "placed"
    in_transit = "in_transit"
    out_for_delivery = "out_for_delivery"
    delivered = "delivered"
    cancelled = "cancelled"

class ShipmentTag(SQLModel, table=True):
    __tablename__="shipment_tag"

    shipment_id: UUID = Field(
        foreign_key="shipment.id",
        primary_key=True,
        ondelete="CASCADE", 
    )
    tag_id: UUID = Field(
        foreign_key="tag.id",
        primary_key=True
    )

class Tag(SQLModel, table=True):
    __tablename__="tag"

    id: UUID = Field(
        sa_column=Column(
            postgresql.UUID,
            default=uuid4,
            primary_key=True
        )
    )
    name: TagName = Field(
        sa_column=Column(
            postgresql.ENUM(
                TagName,
                name="tagname",
                values_callable=lambda obj: [e.value for e in obj],
            ),
            nullable=False,
        )
    )
    instruction: str

    shipments: list["Shipment"] = Relationship(
        back_populates="tags",
        link_model=ShipmentTag,
        sa_relationship_kwargs={"lazy": "immediate"}
    )

# class Order(SQLModel, table=True):
#     shipment_id: UUID = Field(foreign_key="shipment.id", primary_key=True)
#     product_id: UUID = Field(foreign_key="product.id", primary_key=True)

#     created_at: datetime = Field(
#         sa_column=Column(
#             postgresql.TIMESTAMP,
#             default=datetime.now  
#         )
#     )
#     quantity: int

#     shipment: "Shipment" = Relationship(back_populates="orders")
#     product: "Product" = Relationship(back_populates="orders")

# class Product(SQLModel, table=True):
#     id: UUID = Field(
#         sa_column=Column(
#             postgresql.UUID,
#             default=uuid4,
#             primary_key=True
#         )
#     )
#     title: str
#     description: str
#     price: float
#     weight: float

#     orders: list[Order] = Relationship(
#         back_populates="product"
#     )

class Shipment(SQLModel, table=True):
    # Provide table name (defualt: class name)
    __tablename__ = "shipment"

    id: UUID = Field(
        sa_column=Column(
            postgresql.UUID,
            default=uuid4,
            primary_key=True
        )
    )
    created_at: datetime = Field(
        sa_column=Column(
            postgresql.TIMESTAMP,
            default=datetime.now  
        )
    )

    client_contact_email: EmailStr 
    client_contact_phone: str | None = Field(default=None)

    content: str
    weight: float = Field(le=25)
    destination: int
    estimated_delivery: datetime

    # orders: list[Order] = Relationship(
    #     back_populates="shipment"
    # )

    timeline: list["ShipmentEvent"] = Relationship(
        back_populates="shipment",
        sa_relationship_kwargs={
            "lazy": "selectin", 
            "cascade": "all, delete-orphan", 
            "order_by": "ShipmentEvent.created_at"}
    )

    seller_id: UUID = Field(foreign_key="seller.id")  
    seller: "Seller" = Relationship(
        back_populates="shipments",
        sa_relationship_kwargs={"lazy": "selectin"}
    )

    delivery_partner_id: UUID = Field(foreign_key="delivery_partner.id")
    delivery_partner: "DeliveryPartner" = Relationship(
        back_populates="shipments",
        sa_relationship_kwargs={"lazy": "selectin"}
    )

    review: "Review" = Relationship(
        back_populates="shipment",
        sa_relationship_kwargs={
            "lazy": "selectin",
            "cascade": "all, delete-orphan",
        },
    )

    tags: list[Tag] = Relationship(
        back_populates="shipments",
        link_model=ShipmentTag,
        sa_relationship_kwargs={"lazy": "selectin"}
    )

    @property
    def status(self):
        return self.timeline[-1].status if len(self.timeline) > 0 else None

class ShipmentEvent(SQLModel, table=True):
    __tablename__="shipment_event"
    id: UUID = Field(
        sa_column=Column(
            postgresql.UUID,
            default=uuid4,
            primary_key=True
        )
    )
    created_at: datetime = Field(
        sa_column=Column(
            postgresql.TIMESTAMP,
            default=datetime.now  
        )
    )

    location: int
    status: ShipmentStatus
    description: str | None = Field(default=None)

    shipment_id: UUID = Field(foreign_key="shipment.id", ondelete="CASCADE")
    shipment: Shipment = Relationship(
        back_populates="timeline",
        sa_relationship_kwargs={"lazy": "selectin"},
    )

class User(SQLModel):
    name: str

    email: EmailStr = Field(
        sa_column_kwargs={"unique": True},
        index=True  # Optional: adds an index for fast lookups
    )
    email_verified: bool = Field(default=False)
    password_hash: str = Field(exclude=True)    # Will be excluded from model_dump()

    created_at: datetime = Field(
        default_factory=datetime.now,
        sa_type=postgresql.TIMESTAMP,
    ) 

class Seller(User, table=True):
    __tablename__="seller"

    id: UUID = Field(
        sa_column=Column(
            postgresql.UUID,
            default=uuid4,
            primary_key=True
        )
    )

    address: str | None = Field(default=None)
    zip_code: int | None = Field(default=None)

    shipments: list[Shipment] = Relationship(
        back_populates="seller",
        sa_relationship_kwargs={"lazy": "selectin"}
    )

class DeliveryPartner(User, table=True):
    __tablename__="delivery_partner"
    __table_args__ = (
        Index(
            "ix_delivery_partner_serviceable_zip_codes",
            "serviceable_zip_codes",
            postgresql_using="gin",
        ),
        CheckConstraint(
            "active_shipment_count >= 0",
            name="ck_delivery_partner_active_shipment_count_non_negative",
        ),
    )

    id: UUID = Field(
        sa_column=Column(
            postgresql.UUID,
            default=uuid4,
            primary_key=True
        )
    )

    serviceable_zip_codes: list[int] = Field(
        sa_column=Column(postgresql.ARRAY(INTEGER)),
    )
    max_handling_capacity: int
    active_shipment_count: int = Field(
        default=0,
        sa_column_kwargs={"server_default": "0"},
    )

    shipments: list[Shipment] = Relationship(
        back_populates="delivery_partner",
        sa_relationship_kwargs={"lazy": "selectin"}
    )

    @property   # For Sellers or Delivery Partners
    def active_shipments(self):
        return [
            shipment 
            for shipment in self.shipments
            if shipment.status != ShipmentStatus.delivered
            and shipment.status != ShipmentStatus.cancelled
        ]
    
    @property   # For Delivery Partners
    def current_handling_capacity(self):
        return max(self.max_handling_capacity - self.active_shipment_count, 0)

class Review(SQLModel, table=True):
    __tablename__="reviews"

    id: UUID = Field(
        sa_column=Column(
            postgresql.UUID,
            default=uuid4,
            primary_key=True
        )
    )
    created_at: datetime = Field(
        sa_column=Column(
            postgresql.TIMESTAMP,
            default=datetime.now  
        )
    )

    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None)

    shipment_id: UUID = Field(foreign_key="shipment.id", ondelete="CASCADE")
    shipment: Shipment = Relationship(
        back_populates="review",
        sa_relationship_kwargs={"lazy": "selectin"}
    )