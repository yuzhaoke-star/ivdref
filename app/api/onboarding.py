"""
开户与医院归属接口。

路由层的铁律：**这里不写业务逻辑**。
每个接口只做四件事：
    1. 声明路径和方法（@router.post / get / patch）
    2. 声明请求体长什么样（req: XxxRequest）
    3. 依赖注入拿到"当前操作者"和"数据库会话"
    4. 调服务层函数，把结果按响应模型返回

业务规则全在 app/services/ 里。这样同一套规则不会被 HTTP 接口和
后台任务各写一遍——这是"前端一套、后端一套、导出脚本又一套"做法的反面教材。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.domain.permission import Actor
from app.infra.db import get_db
from app.infra.security import get_current_actor
from app.schemas.catalog import (
    AccountCreateRequest,
    AccountResponse,
    BindingApplyRequest,
    BindingRejectRequest,
    BindingResponse,
)
from app.schemas.common import Page, build_page
from app.services import onboarding_service

router = APIRouter(prefix="/api", tags=["开户与归属"])


@router.post("/accounts/merchant", response_model=AccountResponse)
def create_merchant_account(
    req: AccountCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> AccountResponse:
    """商家开户（SPD 管理员）。"""
    return onboarding_service.create_merchant_account(
        db, actor, req.org_name, req.username, req.password
    )


@router.post("/accounts/hospital", response_model=AccountResponse)
def create_hospital_account(
    req: AccountCreateRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> AccountResponse:
    """医院开户（SPD 管理员）。"""
    return onboarding_service.create_hospital_account(
        db, actor, req.org_name, req.username, req.password, req.region_code
    )


@router.post("/bindings", response_model=BindingResponse)
def apply_binding(
    req: BindingApplyRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> BindingResponse:
    """医院提交归属申请。"""
    binding = onboarding_service.apply_binding(db, actor, req.spd_org_id, req.remark)
    return BindingResponse.model_validate(binding)


@router.post("/bindings/{binding_id}/approve", response_model=BindingResponse)
def approve_binding(
    binding_id: int,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> BindingResponse:
    """SPD 管理员审核通过。"""
    binding = onboarding_service.approve_binding(db, actor, binding_id)
    return BindingResponse.model_validate(binding)


@router.post("/bindings/{binding_id}/reject", response_model=BindingResponse)
def reject_binding(
    binding_id: int,
    req: BindingRejectRequest,
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> BindingResponse:
    """SPD 管理员拒绝。"""
    binding = onboarding_service.reject_binding(db, actor, binding_id, req.reason)
    return BindingResponse.model_validate(binding)


@router.get("/bindings", response_model=Page[BindingResponse])
def list_bindings(
    status_filter: str = Query(default="", description="pending / approved / rejected"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> Page[BindingResponse]:
    """归属申请列表（按数据范围自动过滤）。"""
    raw = onboarding_service.list_bindings(db, actor, status_filter, page, size)
    return build_page(raw, BindingResponse)
