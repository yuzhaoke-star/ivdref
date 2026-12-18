"""
组织名录接口 —— 给前端把组织 id 翻译成名称。

这个接口刻意放在最后讲，因为它最能说明一件事：
**接口是给"使用场景"设计的，不是给数据库表设计的。**
organizations 表本来就有，但业务接口只返回 id；
前端需要名称，于是补一个只读的"名录"接口。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.domain.permission import Actor
from app.infra.db import get_db
from app.infra.security import get_current_actor
from app.schemas.directory import OrgResponse, SkuDirectoryResponse
from app.services import directory_service

router = APIRouter(prefix="/api", tags=["名录"])


@router.get("/orgs", response_model=list[OrgResponse])
def list_orgs(
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> list[OrgResponse]:
    """当前登录者可见的组织名录。

    注意这里**没有** assert_can 权限校验——任何登录者都能查自己看得见的名字。
    真正的边界在数据范围里（directory_service.visible_org_ids）：
    你只能看到自己该看到的那几家的名称。
    """
    orgs = directory_service.list_visible_orgs(db, actor)
    return [OrgResponse.model_validate(o) for o in orgs]


@router.get("/sku-directory", response_model=list[SkuDirectoryResponse])
def list_sku_directory(
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> list[SkuDirectoryResponse]:
    """当前登录者可见的商品名录。

    和 /api/skus 的区别：那个接口是"商品管理"（要权限、要分页、要筛选），
    这个接口只解决一件事——把 id 翻译成名称，按"跟你有没有关系"给。
    所以商家虽然不能管理商品目录，但能拿到自己供货的商品名字。
    """
    skus = directory_service.list_visible_skus(db, actor)
    return [SkuDirectoryResponse.model_validate(s) for s in skus]
