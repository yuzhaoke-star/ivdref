"""
权限判定 —— 角色 × 资源 × 操作，集中在矩阵里。

为什么需要这个模块？
--------------------
被分析的原系统权限散落在前端 JS 的各种 isReadOnly / canXxx 变量里，
后端接口只做部分校验。带来的问题是：前端能藏按钮，但拦不住直接调接口的人。

本模块的做法：权限是**数据**（一张矩阵表），不是散落的 if-else。
判定逻辑集中一处，后端每个接口都强制过一遍，前端只是"照着渲染"。

同时这里处理一个关键概念：**数据范围**（scope）。
同样是"读条目"，厂商只能读自己的，医院只能读自己关联的，SPD 能读辖区内的。
"""

from dataclasses import dataclass
from enum import Enum


class Role(str, Enum):
    VENDOR = "vendor"  # 厂商：维护条目、传资质、建供应关联
    SPD_OPERATOR = "spd_operator"  # SPD 普通模式：下单、入库、发货、管库存
    SPD_ADMIN = "spd_admin"  # SPD 管理员模式：审资质、定售价、看全局
    HOSPITAL = "hospital"  # 医院：查条目、下销售单、看自己订单
    MERCHANT = "merchant"  # 商家：只能维护自己的凭证


class Resource(str, Enum):
    CATALOG = "catalog"  # 仪器/试剂条目
    QUALIFICATION = "qualification"  # 资质文件
    CREDENTIAL = "credential"  # 商家凭证
    SUPPLY_RELATION = "supply_relation"  # 供应关联
    SUPPLY_ORDER = "supply_order"  # 供应订单
    SALES_RELATION = "sales_relation"  # 销售关联
    SALES_ORDER = "sales_order"  # 销售订单
    STOCK = "stock"  # 库存
    FINANCE = "finance"  # 收款/付款
    REVERSAL = "reversal"  # 逆向：退货/冲销/盘点
    BINDING = "binding"  # 医院归属 SPD
    MERCHANT_ACCOUNT = "merchant_account"  # 商家开户
    HOSPITAL_ACCOUNT = "hospital_account"  # 医院开户
    WAREHOUSE = "warehouse"  # 仓库
    REQUISITION = "requisition"  # 缺货需求单
    INVOICE_PROFILE = "invoice_profile"  # 发票口径（税率 + 发票类型）


class Action(str, Enum):
    READ = "read"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    APPROVE = "approve"  # 审核
    PLACE_ORDER = "place_order"  # 下单
    RECEIVE = "receive"  # 入库
    SHIP = "ship"  # 发货
    SETTLE = "settle"  # 收付款


# 权限矩阵：角色 → 资源 → 允许的操作。
# 空格表示完全无权限。这张表是全项目唯一的权限定义处。
PERMISSIONS: dict[Role, dict[Resource, set[Action]]] = {
    Role.VENDOR: {
        Resource.CATALOG: {Action.READ, Action.CREATE, Action.UPDATE, Action.DELETE},
        Resource.QUALIFICATION: {Action.READ, Action.CREATE, Action.UPDATE},
        Resource.CREDENTIAL: {Action.READ},
        Resource.SUPPLY_RELATION: {Action.READ, Action.CREATE, Action.UPDATE, Action.DELETE},
        Resource.SALES_RELATION: {Action.READ},
        # 发票口径：只能看，不能改（税率不是厂商定的）
        Resource.INVOICE_PROFILE: {Action.READ},
    },
    Role.SPD_OPERATOR: {
        Resource.CATALOG: {Action.READ},
        Resource.QUALIFICATION: {Action.READ},
        Resource.CREDENTIAL: {Action.READ},
        Resource.SUPPLY_RELATION: {Action.READ},
        Resource.SUPPLY_ORDER: {Action.READ, Action.PLACE_ORDER, Action.RECEIVE, Action.DELETE},
        Resource.SALES_RELATION: {Action.READ},
        Resource.SALES_ORDER: {Action.READ, Action.PLACE_ORDER, Action.SHIP, Action.DELETE},
        Resource.STOCK: {Action.READ},
        Resource.REVERSAL: {Action.READ, Action.CREATE},
        Resource.WAREHOUSE: {Action.READ},
        # 缺货需求单由操作员处理：看得到、能转成采购
        Resource.REQUISITION: {Action.READ, Action.UPDATE},
        Resource.INVOICE_PROFILE: {Action.READ},
    },
    Role.SPD_ADMIN: {
        Resource.CATALOG: {Action.READ},
        Resource.QUALIFICATION: {Action.READ, Action.APPROVE, Action.DELETE},
        Resource.CREDENTIAL: {Action.READ, Action.APPROVE},
        # 管理员可以改供应关联的扣率/货期/发票口径，也可以停用它（DELETE = 停用）
        Resource.SUPPLY_RELATION: {Action.READ, Action.UPDATE, Action.DELETE},
        Resource.SUPPLY_ORDER: {Action.READ},  # 只能看，不能下单、不能入库
        # 销售关联由管理员建立、定价和停用——定价权集中在管理员手里
        Resource.SALES_RELATION: {
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        },
        Resource.SALES_ORDER: {Action.READ, Action.SHIP},
        Resource.STOCK: {Action.READ},
        # 收款登记由 SPD 管理员（财务口径）负责。
        # 注意：发货权限在 SPD_OPERATOR 手里，但**收款不在**——
        # 这正是"货和钱分离"的组织体现：管货的人不能自己确认钱到账。
        Resource.FINANCE: {Action.READ, Action.SETTLE},
        Resource.REVERSAL: {Action.READ, Action.APPROVE},
        Resource.BINDING: {Action.READ, Action.APPROVE},
        Resource.MERCHANT_ACCOUNT: {Action.READ, Action.CREATE},
        Resource.HOSPITAL_ACCOUNT: {Action.READ, Action.CREATE},
        Resource.WAREHOUSE: {Action.READ, Action.CREATE},
        Resource.REQUISITION: {Action.READ},
        # ★ 税率和发票类型只有管理员能定
        Resource.INVOICE_PROFILE: {
            Action.READ,
            Action.CREATE,
            Action.UPDATE,
            Action.DELETE,
        },
    },
    Role.HOSPITAL: {
        Resource.CATALOG: {Action.READ},
        Resource.QUALIFICATION: {Action.READ},
        Resource.CREDENTIAL: {Action.READ},
        Resource.SALES_RELATION: {Action.READ},
        Resource.SALES_ORDER: {Action.READ, Action.PLACE_ORDER, Action.DELETE},
        Resource.FINANCE: {Action.READ},
        # 医院自己发起归属申请（原系统是人工改库，这里给医院正式入口）
        Resource.BINDING: {Action.READ, Action.CREATE},
        # 医院可以提缺货需求——这是 Q6 缺陷的修复入口
        Resource.REQUISITION: {Action.READ, Action.CREATE},
        Resource.INVOICE_PROFILE: {Action.READ},
    },
    Role.MERCHANT: {
        Resource.CREDENTIAL: {Action.READ, Action.CREATE, Action.UPDATE},
        # 商家需要看到"谁在供什么货、给我什么价"，但不能改
        Resource.SUPPLY_RELATION: {Action.READ},
        Resource.SUPPLY_ORDER: {Action.READ},
        Resource.INVOICE_PROFILE: {Action.READ},
    },
}


class PermissionDenied(PermissionError):
    """权限不足。"""


def can(role: Role, resource: Resource, action: Action) -> bool:
    """纯判定：这个角色能不能对资源做这个操作。"""
    return action in PERMISSIONS.get(role, {}).get(resource, set())


def assert_can(role: Role, resource: Resource, action: Action) -> None:
    """强制校验，后端每个接口都要调。"""
    if not can(role, resource, action):
        raise PermissionDenied(f"{role.value} 无权对 {resource.value} 执行 {action.value}")


@dataclass(frozen=True)
class Actor:
    """当前操作者。"""

    user_id: int
    role: Role
    org_id: int  # 所属组织（厂商/医院/商家/SPD 各自的 id）
    region_code: str = ""  # SPD 管辖区域


def scope_allowed(actor: Actor, resource: Resource, owner_org_id: int) -> bool:
    """数据范围判定：能不能看这条属于 owner_org_id 的数据。

    光有"读"权限不够，还要数据在你的范围内。
    """
    if actor.role is Role.SPD_ADMIN:
        # 管理员模式看全局
        return True

    if actor.role is Role.SPD_OPERATOR:
        # 普通模式只能看自己经手的
        return owner_org_id == actor.org_id

    # 厂商/医院/商家：一律只能看自己的
    return owner_org_id == actor.org_id


def assert_scope(actor: Actor, resource: Resource, owner_org_id: int) -> None:
    if not scope_allowed(actor, resource, owner_org_id):
        raise PermissionDenied(
            f"用户 {actor.user_id} 越权访问组织 {owner_org_id} 的 {resource.value}"
        )
