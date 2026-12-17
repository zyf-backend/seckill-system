from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Product, SeckillActivity
from app.schemas import ActivityOut, ProductOut

router = APIRouter(prefix="/products", tags=["products"])


@router.get("", response_model=list[ProductOut])
def list_products(db: Session = Depends(get_db)):
    return db.scalars(select(Product).order_by(Product.id)).all()


@router.get("/activities", response_model=list[ActivityOut])
def list_activities(db: Session = Depends(get_db)):
    return db.scalars(select(SeckillActivity).order_by(SeckillActivity.id)).all()
