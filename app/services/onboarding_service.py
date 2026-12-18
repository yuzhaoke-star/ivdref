"""
开户与医院归属服务。

这一层叫"服务层"，它的职责是：**把一次业务操作需要的多个步骤串起来**。
比如开户 = 建组织 + 建用户 + 写审计，三步必须一起成功或一起失败（事务）。

每个函数都遵循同一个套路（你可以照着这个套路写新功能）：
    1. assert_can(...)        权限校验：这个人能不能做这件事
    2. 业务校验               数据合不合法、存不存在、会不会冲突
    3. 写库（db.add / flush） 真正改数据
    4. write_audit(...)       留痕：谁在什么时候做了什么
    5. db.commit()            提交事务：前面所有改动一起生效
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.permission import Action, Actor, Resource, Role, assert_can
from app.infra.audit import write_audit
from app.infra.pagination import Page, paginate
from app.infra.security import hash_password
from app.models.identity import Organization, User
from app.models.onboarding import BindingStatus, HospitalBinding

# 密码最短长度。这是原系统"明文存密码"之外另一个问题：弱密码。
MIN_PASSWORD_LEN = 8


# ───────────────────────── 开户 ─────────────────────────


def _create_org_with_user(
    db: Session,
    org_type: str,
    org_name: str,
    username: str,
    password: str,
    region_code: str = "",
) -> tuple[Organization, User]:
    """建一个组织，并给它配一个登录账号。

    私有函数（名字以 _ 开头）：只给本模块内部用，外部不要直接调。
    商家开户和医院开户都要"建组织+建用户"，所以把公共部分抽出来复用。

    ★ 注意 db.flush()：
        flush 是"把改动发给数据库执行，但还不提交事务"。
        它的作用是拿到数据库生成的自增 id（org.id），因为后面的 user 要引用它。
        真正提交要等最外层的 db.commit()——这样组织、用户、审计三条记录
        要么一起成功，要么一起回滚，不会出现"建了组织但没建成用户"的半吊子状态。
    """
    if len(password) < MIN_PASSWORD_LEN:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"密码至少 {MIN_PASSWORD_LEN} 位",
        )

    if db.scalar(select(User).where(User.username == username)) is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"用户名 {username} 已存在")

    org = Organization(org_type=org_type, name=org_name, region_code=region_code)
    db.add(org)
    db.flush()  # 拿到 org.id

    user = User(
        username=username,
        password_hash=hash_password(password),  # ★ 只存哈希，绝不存明文
        org_id=org.id,
    )
    db.add(user)
    db.flush()

    return org, user


def create_merchant_account(
    db: Session, actor: Actor, org_name: str, username: str, password: str
) -> dict:
    """商家开户。

    对应原系统 Q5 缺陷：原系统里商家**没有任何开户入口**，
    只能靠人工往数据库里插记录，而且密码是明文存的。
    """
    assert_can(actor.role, Resource.MERCHANT_ACCOUNT, Action.CREATE)

    org, user = _create_org_with_user(db, "merchant", org_name, username, password)

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_merchant_account",
        resource_type="organization",
        resource_id=org.id,
        detail={"org_name": org_name, "username": username},
    )
    db.commit()

    return {"org_id": org.id, "user_id": user.id, "username": user.username}


def create_hospital_account(
    db: Session,
    actor: Actor,
    org_name: str,
    username: str,
    password: str,
    region_code: str = "",
) -> dict:
    """医院开户。由 SPD 管理员发起（医院是采购方，账号由服务方代开）。"""
    assert_can(actor.role, Resource.HOSPITAL_ACCOUNT, Action.CREATE)

    org, user = _create_org_with_user(
        db, "hospital", org_name, username, password, region_code
    )

    write_audit(
        db,
        actor_id=actor.user_id,
        action="create_hospital_account",
        resource_type="organization",
        resource_id=org.id,
        detail={"org_name": org_name, "username": username, "region_code": region_code},
    )
    db.commit()

    return {"org_id": org.id, "user_id": user.id, "username": user.username}


# ───────────────────────── 医院归属 SPD ─────────────────────────


def _get_approved_binding(db: Session, hospital_org_id: int) -> HospitalBinding | None:
    """查这家医院当前生效的归属。"""
    return db.scalar(
        select(HospitalBinding).where(
            HospitalBinding.hospital_org_id == hospital_org_id,
            HospitalBinding.status == BindingStatus.APPROVED.value,
        )
    )


def apply_binding(
    db: Session, actor: Actor, spd_org_id: int, remark: str = ""
) -> HospitalBinding:
    """医院提交归属申请。

    对应原系统 Q1 缺陷：原系统里医院归属是人工改数据库改出来的，没有流程。
    这里医院自己提交申请，SPD 管理员审核，全程留痕。
    """
    assert_can(actor.role, Resource.BINDING, Action.CREATE)

    spd = db.get(Organization, spd_org_id)
    if spd is None or spd.org_type != "spd" or not spd.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "目标 SPD 不存在或已停用")

    existing = _get_approved_binding(db, actor.org_id)
    if existing is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"本院已归属 SPD（组织 id={existing.spd_org_id}），如需变更请先解除归属",
        )

    duplicate = db.scalar(
        select(HospitalBinding).where(
            HospitalBinding.hospital_org_id == actor.org_id,
            HospitalBinding.spd_org_id == spd_org_id,
            HospitalBinding.status == BindingStatus.PENDING.value,
        )
    )
    if duplicate is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "已有待审核的申请，请勿重复提交")

    binding = HospitalBinding(
        hospital_org_id=actor.org_id,
        spd_org_id=spd_org_id,
        status=BindingStatus.PENDING.value,
        remark=remark,
        applied_by=actor.user_id,
    )
    db.add(binding)
    db.flush()

    write_audit(
        db,
        actor_id=actor.user_id,
        action="apply_binding",
        resource_type="hospital_binding",
        resource_id=binding.id,
        detail={"spd_org_id": spd_org_id},
    )
    db.commit()
    return binding


def approve_binding(db: Session, actor: Actor, binding_id: int) -> HospitalBinding:
    """SPD 管理员审核通过归属申请。"""
    assert_can(actor.role, Resource.BINDING, Action.APPROVE)

    binding = db.get(HospitalBinding, binding_id)
    if binding is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归属申请不存在")

    # ★ 数据范围校验：管理员只能审核"申请归属到自己这个 SPD"的单子。
    # 光有 APPROVE 权限不够，还得这条数据在你的地盘里。
    if binding.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能审核归属本 SPD 的申请")

    if binding.status != BindingStatus.PENDING.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该申请已被处理过")

    existing = _get_approved_binding(db, binding.hospital_org_id)
    if existing is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"该医院已归属其他 SPD（组织 id={existing.spd_org_id}）",
        )

    binding.status = BindingStatus.APPROVED.value
    binding.approved_by = actor.user_id

    # 这家医院其他的待审申请自动关闭——一家医院只能归属一个 SPD。
    # 注意：这些记录**不删除**，只是状态变成 rejected，历史要留痕。
    others = db.scalars(
        select(HospitalBinding).where(
            HospitalBinding.hospital_org_id == binding.hospital_org_id,
            HospitalBinding.status == BindingStatus.PENDING.value,
            HospitalBinding.id != binding.id,
        )
    ).all()
    for other in others:
        other.status = BindingStatus.REJECTED.value
        other.reject_reason = "该医院已归属其他 SPD（系统自动关闭）"

    write_audit(
        db,
        actor_id=actor.user_id,
        action="approve_binding",
        resource_type="hospital_binding",
        resource_id=binding.id,
        detail={"hospital_org_id": binding.hospital_org_id},
    )
    db.commit()
    return binding


def reject_binding(
    db: Session, actor: Actor, binding_id: int, reason: str
) -> HospitalBinding:
    """SPD 管理员拒绝归属申请。"""
    assert_can(actor.role, Resource.BINDING, Action.APPROVE)

    binding = db.get(HospitalBinding, binding_id)
    if binding is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "归属申请不存在")
    if binding.spd_org_id != actor.org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能审核归属本 SPD 的申请")
    if binding.status != BindingStatus.PENDING.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该申请已被处理过")

    binding.status = BindingStatus.REJECTED.value
    binding.approved_by = actor.user_id
    binding.reject_reason = reason

    write_audit(
        db,
        actor_id=actor.user_id,
        action="reject_binding",
        resource_type="hospital_binding",
        resource_id=binding.id,
        detail={"reason": reason},
    )
    db.commit()
    return binding


def list_bindings(
    db: Session, actor: Actor, status_filter: str = "", page: int = 1, size: int = 20
) -> Page:
    """归属申请列表。按数据范围过滤：医院只看自己的，SPD 管理员只看本辖区的。"""
    assert_can(actor.role, Resource.BINDING, Action.READ)

    stmt = select(HospitalBinding)
    if actor.role is Role.HOSPITAL:
        stmt = stmt.where(HospitalBinding.hospital_org_id == actor.org_id)
    elif actor.role is Role.SPD_ADMIN:
        stmt = stmt.where(HospitalBinding.spd_org_id == actor.org_id)
    # 其他角色没有 BINDING 的读权限，前面 assert_can 已经拦掉了

    if status_filter:
        stmt = stmt.where(HospitalBinding.status == status_filter)

    return paginate(db, stmt.order_by(HospitalBinding.id.desc()), page, size)
