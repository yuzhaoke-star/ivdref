"""
安全基础设施：密码哈希与 JWT 令牌。

原系统的两个安全问题在这里被根治：
    1. 商家密码明文存储、明文比对 → 这里用 bcrypt 哈希
    2. 登录状态靠前端 cookie 里的明文字段判断 → 这里用签名过的 JWT

bcrypt 是什么？
--------------
一种专门用于密码的哈希算法。它有两个特点：
    - 不可逆：从哈希值推不出原始密码
    - 自带"盐"：同一个密码每次哈希结果都不同，防止彩虹表攻击
登录时不是"解密比对"，而是"把输入的密码再哈希一次，看是否匹配"。

JWT 是什么？
-----------
JSON Web Token。登录成功后服务端签发一个令牌（一个长字符串）给客户端，
之后客户端每次请求都带上它。服务端只需验证签名就能确认"这是谁"，
不需要在服务端存会话——这让服务可以水平扩展。
"""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.domain.permission import Actor, Role
from app.infra.db import get_db
from app.models.identity import User

# HTTPBearer 让 FastAPI 自动从请求头 Authorization: Bearer <token> 里取令牌
security_scheme = HTTPBearer(auto_error=False)


def hash_password(plain: str) -> str:
    """把明文密码变成哈希值。入库前调用。"""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """验证密码是否正确。登录时调用。

    注意：这里没有"解密"操作——bcrypt 不可逆，只能正向验证。
    """
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, role: str, org_id: int) -> str:
    """签发 JWT。

    payload 里放"这个令牌代表谁"，注意**绝不能放密码等敏感信息**——
    JWT 只是签名过，不是加密过，任何人都能解开看里面的内容。
    """
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes
    )
    payload = {
        "sub": str(user_id),  # subject：令牌的主人
        "role": role,
        "org_id": org_id,
        "exp": expire,  # 过期时间
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def get_current_actor(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> Actor:
    """从请求中解析出"当前操作者"。

    这是 FastAPI 的依赖注入：任何接口只要在参数里写
        actor: Actor = Depends(get_current_actor)
    就会自动执行鉴权，没登录或令牌无效直接返回 401。
    """
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未提供认证令牌")

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "令牌已过期")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "令牌无效")

    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户不存在或已停用")

    return Actor(
        user_id=user.id,
        role=Role(payload["role"]),
        org_id=user.org_id,
    )
