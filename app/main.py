"""
应用入口。

启动方式：
    uvicorn app.main:app --reload

启动后访问：
    http://127.0.0.1:8000/       前端页面（本次新增）
    http://127.0.0.1:8000/docs    交互式 API 文档（Swagger）
    http://127.0.0.1:8000/health  健康检查
"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import (
    auth,
    catalog,
    directory,
    onboarding,
    orders,
    requisitions,
    routes,
)
from app.domain.order_fsm import TransitionError
from app.domain.permission import PermissionDenied
from app.domain.reversal import ReversalError

# 前端文件所在目录。用 __file__ 推算，保证在哪个工作目录启动都能找到。
WEB_DIR = Path(__file__).resolve().parent / "web" / "static"

# FastAPI() 创建应用实例。title/description 会显示在自动生成的文档里
app = FastAPI(
    title="IVD Reference Implementation",
    description=(
        "体外诊断供应链管理参考实现。\n\n"
        "设计目标：规避 IVD 供应链系统里的 8 类常见设计问题——\n"
        "- 库存口径单一来源（Q3）\n"
        "- 资金与履约状态分离（Q4）\n"
        "- 逆向流程一等公民（Q8）\n"
        "- 交易主体锁定（Q2）\n"
        "- 权限集中判定\n"
        "- 凭证不落源码、敏感数据外发需审批（Q7）"
    ),
    version="0.1.0",
)

# 把路由挂载到应用上。include_router 相当于"把另一个文件里定义的接口接进来"
app.include_router(auth.router)
app.include_router(routes.router)
app.include_router(onboarding.router)
app.include_router(catalog.router)
app.include_router(orders.router)
app.include_router(requisitions.router)
app.include_router(directory.router)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    """返回前端页面。

    ★ 为什么只有 "/" 一个页面路由？
    因为前端用的是**哈希路由**（#/stock、#/orders）。
    浏览器地址栏里 # 后面的内容不会发给服务器，所以服务器只需要处理 "/"。
    好处是刷新任何页面都不会 404，也不需要服务器配"通配路由"。
    """
    return FileResponse(WEB_DIR / "index.html")


# 把 /static 这个路径前缀，映射到磁盘上的前端资源目录。
# 注意它必须写在所有 API 路由**之后**——否则 /static 会抢占别的路径。
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.exception_handler(PermissionDenied)
async def permission_denied_handler(request: Request, exc: PermissionDenied) -> JSONResponse:
    """把领域层的权限异常翻译成 HTTP 403。

    为什么需要这一段？
    ------------------
    领域层（app/domain/permission.py）不依赖 Web 框架，所以它抛的是自己的
    PermissionDenied，而不是 FastAPI 的 HTTPException。
    如果不在这里登记处理器，FastAPI 不认识这个异常，会直接返回 500
    "服务器内部错误"——明明是"你没权限"，客户端却以为是程序崩了。

    异常处理器就是"翻译官"：把内部异常翻译成对外的 HTTP 状态码。
    """
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(TransitionError)
async def transition_error_handler(request: Request, exc: TransitionError) -> JSONResponse:
    """把状态机的非法流转翻译成 HTTP 400。

    状态机（app/domain/order_fsm.py）拒绝非法流转时抛 TransitionError。
    比如"已发货的订单不能取消"——这是业务规则不允许，不是程序出错，
    所以应该返回 400（请求不合理），而不是 500（服务器崩了）。
    """
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ReversalError)
async def reversal_error_handler(request: Request, exc: ReversalError) -> JSONResponse:
    """把逆向流程的业务校验失败翻译成 HTTP 400。

    比如"原因不少于 5 个字""必须关联原始单据"——这些都是请求不合理，
    不是服务器出错。不翻译的话会变成 500，前端只能显示"服务器内部错误"。
    """
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/health", tags=["系统"])
def health() -> dict:
    """健康检查接口。部署时用来判断服务是否起来了。"""
    return {"status": "ok"}
