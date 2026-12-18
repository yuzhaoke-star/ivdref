"""
API 路由层 —— HTTP 接口定义。

FastAPI 是什么？
---------------
一个现代 Python Web 框架。你写一个函数、加一个装饰器，它就变成一个 HTTP 接口：

    @router.post("/login")
    def login(req: LoginRequest):
        ...

FastAPI 会自动帮你：
    - 解析请求体 JSON 并用 Pydantic 校验
    - 通过依赖注入（Depends）做鉴权
    - 生成交互式 API 文档（访问 /docs 就能看到 Swagger 界面）
    - 序列化成 JSON 返回

这个文件只做三件事：定义路由、依赖注入、把请求转给服务层。
业务逻辑一律不在这里写。
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.permission import Actor, Role
from app.infra.db import get_db
from app.infra.security import create_access_token, get_current_actor, verify_password
from app.models.identity import Organization, User
from app.schemas.api import LoginRequest, LoginResponse

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    """登录，签发 JWT。

    SPD 有两种模式（操作员/管理员），登录时必须明确指定 role——
    这样权限边界由服务端决定，而不是像一些旧实现那样靠"勾选+第二套密码"。
    """
    user = db.scalar(select(User).where(User.username == req.username))
    if user is None or not verify_password(req.password, user.password_hash):
        # 统一提示，不区分"用户不存在"和"密码错"，避免暴露账号是否存在
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户名或密码错误")

    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "账号已停用")

    org = db.get(Organization, user.org_id)
    if org is None or not org.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "所属组织已停用")

    role = _resolve_role(org.org_type, req.role)

    token = create_access_token(user_id=user.id, role=role.value, org_id=user.org_id)
    return LoginResponse(access_token=token, role=role.value, org_id=user.org_id)


def _resolve_role(org_type: str, requested: str) -> Role:
    """根据组织类型和请求的角色，确定最终角色。

    SPD 必须显式指定模式；其他组织类型直接由组织类型决定。
    """
    if org_type == "spd":
        if requested == "admin":
            return Role.SPD_ADMIN
        if requested == "operator":
            return Role.SPD_OPERATOR
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "SPD 登录必须指定 role: operator 或 admin",
        )

    mapping = {
        "vendor": Role.VENDOR,
        "hospital": Role.HOSPITAL,
        "merchant": Role.MERCHANT,
    }
    if org_type not in mapping:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"未知组织类型 {org_type}")

    return mapping[org_type]


@router.get("/me")
def me(actor: Actor = Depends(get_current_actor)) -> dict:
    """查看当前登录者信息。

    Depends(get_current_actor) 会在这个函数执行前自动完成鉴权，
    没带有效令牌直接返回 401。
    """
    return {
        "user_id": actor.user_id,
        "role": actor.role.value,
        "org_id": actor.org_id,
    }
