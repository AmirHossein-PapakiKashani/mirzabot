from fastapi import APIRouter, HTTPException, Request, status

router = APIRouter(tags=["payments"])


@router.post("/{provider}", include_in_schema=False)
async def payment_webhook(provider: str, request: Request) -> dict[str, str]:
    """Safe placeholder: reject until a configured adapter verifies this provider's signature."""
    del request
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"Payment provider '{provider}' is not configured",
    )
