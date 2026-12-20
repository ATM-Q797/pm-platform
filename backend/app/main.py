"""FastAPI 应用入口。
	
- 挂载所有路由
- 配置 CORS（通过环境变量 CORS_ORIGINS 控制，开发默认 localhost）
- 启动时确保导入所有模型
- 启动时校验生产环境安全配置
"""
from __future__ import annotations

import logging
import os

from dotenv import load_dotenv
load_dotenv()  # 加载 backend/.env（本地开发免手动设环境变量）

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (注册 ORM 模型)
from app.core.logging import setup_logging
from app.core.security import APP_ENV, SECRET_KEY, _DEV_FALLBACK_SECRET
from app.models import User
from app.routers import (
    analysis,
    audit,
    auth,
    dashboard,
    dependencies,
    exports,
    imports,
    phases,
    projects,
    process_data,
    process_data_backfill,
    process_data_sync_jobs,
    project_dynamics,
    report,
    resources,
    sync_config,
    sync_endpoints,
    team_efficiency,
    templates,
    users,
)

logger = logging.getLogger(__name__)

# 初始化日志
setup_logging()

app = FastAPI(
    title="智能终端研发项目管理平台 API",
    description="硬件研发项目管理平台后端 — 项目规格见 docs/PROJECT_SPEC.md",
    version="0.3.0",
)

# ---------------------------------------------------------------------------
# CORS 配置
# - 生产环境：通过 CORS_ORIGINS 环境变量设置（逗号分隔），如:
#     CORS_ORIGINS=https://pm.example.com,https://www.pm.example.com
# - 开发环境：默认允许 localhost 常用端口
# ---------------------------------------------------------------------------
_CORS_ORIGINS_ENV = os.environ.get("CORS_ORIGINS", "")
if _CORS_ORIGINS_ENV:
    _allow_origins = [o.strip() for o in _CORS_ORIGINS_ENV.split(",") if o.strip()]
else:
    _allow_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allow_origins,
    allow_credentials=True,  # 允许携带 Cookie（认证必需）
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# 禁缓存中间件（消除冲突后黄框滞留排查结论，2026-08-30）：
# GET /api/* 响应不带 Cache-Control 时，Chrome 走启发式缓存——消除冲突后前端重拉
# /conflicts 命中旧响应，界面看不到变化（刷新页面才绕过缓存）。API 数据一律 no-store;
# 前端静态资源不受影响（vite/nginx 自行管理）。
# ---------------------------------------------------------------------------
@app.middleware("http")
async def _no_cache_for_api(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


for r in (auth, users, audit, projects, project_dynamics, phases, dependencies, resources, sync_config, sync_endpoints, process_data, process_data_backfill, process_data_sync_jobs, templates, imports, exports, dashboard, analysis, report, team_efficiency):
    app.include_router(r.router)


# ---------------------------------------------------------------------------
# reporter（填报人）API 封锁门（信息填报一期 §3.1；2026-11-23 方法级放开项目列表只读预览）
# 设计预期靠 require_role 白名单默认拒绝，实测既有接口多为仅登录（get_current_user）
# 或无鉴权（resources/dashboard/templates 只读面），reporter 可穿透——故在应用层
# 统一设门。2026-11-23 起（用户四点裁定：范围A全量/方法级开门/viewer只读形态/专项隔离）：
#   1) /api/report、/api/auth 全方法放行（填报页 + 登录/登出/改密）；
#   2) 只读面（GET/HEAD/OPTIONS）放行项目列表/详情/阶段/资源列表/变更事件——
#      开门面 = ProjectListPage/ProjectDetailPage 及子组件（GanttChart、PhaseEditor
#      readonly、变更情况、趋势）实际调用的完整闭包，多一个不开；
#   3) 收藏星标单点豁免（PUT/DELETE ^/api/projects/\d+/favorite$）——个人视图偏好，
#      沿 viewer 分级先例（观察者权限分级 2026-11-11）；
#   4) 其余一切写方法（POST/PUT/PATCH/DELETE）仍 403——建/改/删闭环仍在填报页
#      （report.py 自有接口 + 应用层范围校验），写面与数据面不受影响。
# 专项项目隔离不依赖本门：/api/projects/special 挂 require_role(admin,manager)，
# 详情/甘特等对专项项目挂 check_special_project_access，reporter 直敲亦 403。
# 旧路由零改动；封锁面由 test_report_auth.py 矩阵核验。
# ---------------------------------------------------------------------------
_REPORT_ALLOWED_PREFIXES = ("/api/report", "/api/auth")
# 只读面前缀：列表页/详情页下钻读（projects/phases 域内 GET 均只读端点，写方法仍拒）
_REPORT_READ_PREFIXES = ("/api/projects", "/api/phases")
# 只读面精确路径：资源仅放行列表（heatmap/conflicts/workload 属资源负载页，不在开门面）；
# 变更事件为详情页「变更情况」时间线
_REPORT_READ_PATHS = ("/api/resources", "/api/resources/", "/api/data-change-events")
# 收藏豁免：仅 PUT/DELETE 的 /api/projects/{id}/favorite 精确形状
_REPORT_FAVORITE_SHAPE = r"^/api/projects/\d+/favorite$"
_REPORT_READ_METHODS = ("GET", "HEAD", "OPTIONS")


def _reporter_allowed(path: str, method: str) -> bool:
    """reporter 请求是否放行（方法级白名单，2026-11-23 项目列表只读预览批）。"""
    if any(path.startswith(p) for p in _REPORT_ALLOWED_PREFIXES):
        return True
    import re
    if re.match(_REPORT_FAVORITE_SHAPE, path) and method in ("PUT", "DELETE"):
        return True  # 收藏星标：个人视图偏好写豁免（viewer 先例）
    if method in _REPORT_READ_METHODS and (
        any(path.startswith(p) for p in _REPORT_READ_PREFIXES) or path in _REPORT_READ_PATHS
    ):
        return True  # 只读面：列表/详情/阶段/资源列表/变更事件
    return False


@app.middleware("http")
async def _reporter_lockdown(request, call_next):
    path = request.url.path
    if path.startswith("/api") and not _reporter_allowed(path, request.method):
        # 仅查登录身份（token 在 Cookie），未登录交给原路由的鉴权逻辑
        from app.core.security import COOKIE_NAME, decode_access_token
        token = request.cookies.get(COOKIE_NAME)
        payload = decode_access_token(token) if token else None
        if payload is not None:
            try:
                sub = int(payload.get("sub"))
            except (TypeError, ValueError):
                sub = None
            if sub is not None:
                # 沿用请求级会话：优先测试 override 的 get_db，否则默认 SessionLocal
                from app.database import SessionLocal, get_db
                override = request.app.dependency_overrides.get(get_db)
                db = override() if override else SessionLocal()
                session = next(db) if override else db
                try:
                    user = session.get(User, sub)
                    if user is not None and user.is_active and user.role == "reporter":
                        from fastapi.responses import JSONResponse
                        return JSONResponse(status_code=403, content={"detail": "填报人仅可访问信息填报接口"})
                finally:
                    if override:
                        try:
                            next(db)
                        except StopIteration:
                            pass
                    else:
                        session.close()
    return await call_next(request)


# ---------------------------------------------------------------------------
# 启动时安全校验
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def _startup_security_check():
    """启动时自动建表（幂等，只建缺失的表）+ 生产环境安全校验。"""
    from app.database import Base, engine
    Base.metadata.create_all(engine)
    logger.info("数据库表已确认/创建（Base.metadata.create_all）")
    # 幂等 ALTER：user_account.position（岗位，8-4/导航简化批次）
    from sqlalchemy import text
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TABLE user_account ADD COLUMN position VARCHAR(50)"))
            conn.commit()
            logger.info("已添加 user_account.position 列")
        except Exception:
            pass  # 列已存在则跳过
    if APP_ENV == "production":
        if SECRET_KEY == _DEV_FALLBACK_SECRET or len(SECRET_KEY) < 32:
            raise RuntimeError(
                "生产环境必须设置安全的 JWT_SECRET_KEY（至少32字符）。"
                "生成方式: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        logger.info("生产环境安全检查通过 (APP_ENV=production)")
    else:
        logger.info("开发模式启动 (APP_ENV=development)")


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------
@app.get("/", tags=["健康检查"])
def root():
    return {"status": "ok", "service": "pm-platform-api", "docs": "/docs"}


@app.get("/health", tags=["健康检查"])
def health():
    """深度健康检查：验证 DB 连接是否正常。"""
    from app.database import engine
    from sqlalchemy import text

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as e:
        db_status = f"error: {e}"

    overall = "ok" if db_status == "ok" else "degraded"
    return {
        "status": overall,
        "service": "pm-platform-api",
        "env": APP_ENV,
        "database": db_status,
    }
