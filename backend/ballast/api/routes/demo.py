from fastapi import APIRouter, Depends

from ballast.api.deps import Principal, require
from ballast.demo import SCENARIOS
from ballast.permissions import Perm

router = APIRouter(prefix="/demo", tags=["demo"])


@router.get("/scenarios")
async def scenarios(principal: Principal = Depends(require(Perm.EXEC_READ))):
    return {"items": SCENARIOS}
