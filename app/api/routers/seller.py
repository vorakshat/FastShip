from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.templating import Jinja2Templates
from pydantic import EmailStr

from app.api.dependencies import SellerServiceDep, get_seller_access_token
from app.api.schemas.seller import SellerCreate, SellerRead
from app.api.tag import APITag
from app.database.models import Seller
from app.database.redis import add_jti_to_blacklist
from app.utils import TEMPLATE_DIR

router = APIRouter(prefix="/seller", tags=[APITag.SELLER])

from app.config import app_settings


### Register a seller
@router.post("/signup", response_model=SellerRead)
async def register_seller(seller: SellerCreate, service: SellerServiceDep) -> Seller:
    return await service.add(seller)

### Login the seller and get a token back
@router.post("/token")
async def login_seller(request_form: Annotated[OAuth2PasswordRequestForm, Depends()], service: SellerServiceDep):
    token = await service.token(request_form.username, request_form.password)

    return {
    "access_token": token,
    "token_type": "bearer",
    }

### Verify Seller Email
@router.get("/verify")
async def verify_seller_email(token: str, service: SellerServiceDep):
    await service.verify_email(token)
    return {"detail": "Account is verified"}

### Email password reset link   
@router.post("/forgot_password")
async def forgot_password(email: EmailStr, service: SellerServiceDep):
    await service.send_password_reset_link(email, router.prefix)
    return {"detail": "Check email for password reset link"}

### Reset password form
@router.get("/reset_password_form")
async def get_reset_password_form(request: Request, token: str):
    templates = Jinja2Templates(TEMPLATE_DIR)

    return templates.TemplateResponse(
        request=request,
        name="password/reset.html",
        context={
            "reset_url": f"http://{app_settings.APP_DOMAIN}{router.prefix}/reset_password?token={token}"
        }
    )

### Reset seller password
@router.post("/reset_password")
async def reset_password(request: Request, token: str, password: Annotated[str, Form()], service: SellerServiceDep):
    is_success = await service.reset_password(token, password)

    templates = Jinja2Templates(TEMPLATE_DIR)

    return templates.TemplateResponse(
        request=request,
        name="password/reset_success.html" if is_success else "password/reset_failed.html"
    )

### Logout the seller - blacklist the token
# To blacklist a token assign unique Id to each token geneated n maintain a list of blacklisted token in Redis 
@router.post("/logout")
async def logout_seller(token_data: Annotated[dict, Depends(get_seller_access_token)]):
    await add_jti_to_blacklist(token_data["jti"], exp=token_data.get("exp"))
    return {
        "detail": "Successfully logged out"
    }