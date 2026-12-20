#!/usr/bin/env bash
# ============================================================
# PM 平台一键更新（裸机部署）— 不丢失数据
# ============================================================
# 前置条件（本机已上传）：
#   /opt/pm-platform.zip   ← git archive 打包的最新代码
#   /tmp/pm-dist/          ← npm run build 的最新前端产物
#     （规范路径缺失时自动兑底 /tmp/dist —— tar/unzip 直解压落点，工程债① 2026-11-03）
#
# 用法：bash /opt/pm-platform/deploy/update.sh
# 数据安全：本脚本不触碰数据库（数据在 docker pg_data 卷 / PostgreSQL 中）；
#   .env / venv 不在 zip 里，更新全程零触碰
# 可覆盖常量：下方七个常量可用同名环境变量覆盖（缺省 = 现行值）——沙箱测试注入面，
#   生产不设变量即为缺省行为（设计档《裸机更新与回滚链》§4.2）
# ============================================================
set -euo pipefail

FRONT_DIR="${FRONT_DIR:-/var/www/pm-platform}"
PROJECT_DIR="${PROJECT_DIR:-/opt/pm-platform}"
CODE_ZIP="${CODE_ZIP:-/opt/pm-platform.zip}"
DIST_DIR="${DIST_DIR:-/tmp/pm-dist}"
DIST_FALLBACK_DIR="${DIST_FALLBACK_DIR:-/tmp/dist}"
BACKUP_DIR="${BACKUP_DIR:-/opt/backup}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health}"

MANIFEST_FILE="$PROJECT_DIR/deploy/.update-manifest.txt"
PROJECT_PARENT="$(dirname "$PROJECT_DIR")"

echo "=================================================="
echo "  PM 平台更新（裸机部署）"
echo "=================================================="

# 0. 检查输入文件
[ -f "$CODE_ZIP" ] || { echo "[错误] 未找到代码包: $CODE_ZIP（请先 scp 上传）"; exit 1; }

# 前端产物目录自动解析（工程债①：2026-10-30 两次踩坑——tar -C frontend dist / unzip 的解压落点是
#   兑底路径而非规范路径）。仅在规范路径缺失时兑底，避免规范路径存在时误用旁支产物
if [ ! -d "$DIST_DIR" ] && [ -d "$DIST_FALLBACK_DIR" ]; then
    # 完整性判据 = index.html 存在且 assets 非空（三处判据同形，设计档 §3.2）
    if [ -f "$DIST_FALLBACK_DIR/index.html" ] && [ -n "$(ls -A "$DIST_FALLBACK_DIR/assets" 2>/dev/null)" ]; then
        echo "    规范路径 $DIST_DIR 不存在，自动改用 $DIST_FALLBACK_DIR（直解压落点）"
        DIST_DIR="$DIST_FALLBACK_DIR"
    fi
fi

[ -d "$DIST_DIR" ] || { echo "[错误] 未找到前端产物: $DIST_DIR（也未见完整的 $DIST_FALLBACK_DIR；请上传解压后重试）"; exit 1; }

# scp -r 嵌套防御：目标目录已存在时 dist 会被复制成 dist/dist/ 子目录
if [ -d "$DIST_DIR/dist" ]; then
    # 完整性：index.html + assets 均需存在（防止 scp 中断时误切换残缺前端）
    if [ -f "$DIST_DIR/dist/index.html" ] && [ -n "$(ls -A "$DIST_DIR/dist/assets" 2>/dev/null)" ]; then
        echo "    检测到嵌套目录，改用 $DIST_DIR/dist"
        DIST_DIR="$DIST_DIR/dist"
    else
        echo "    [警告] 检测到嵌套目录但内容不完整（缺 index.html 或 assets），仍使用 $DIST_DIR 平铺文件"
    fi
fi

# 最终源目录硬校验：与兑底/嵌套两分支判据同形——index.html 存在且 assets 非空；
# 失败点名缺失对象，绝不带残缺源进入备份与任何更新动作（六缺陷 #2）
MISSING=""
[ -f "$DIST_DIR/index.html" ] || MISSING="index.html"
[ -n "$(ls -A "$DIST_DIR/assets" 2>/dev/null)" ] || MISSING="${MISSING:+$MISSING 与 }assets"
if [ -n "$MISSING" ]; then
    echo "[错误] 前端产物不完整（$DIST_DIR 缺 $MISSING），请重新上传 dist 后再更新"
    exit 1
fi

# 1. 备份当前版本（回滚保障）——打包「被替换前的在用代码」而非新上传的 zip（六缺陷 #1）
mkdir -p "$BACKUP_DIR"
BACKUP_FILE="$BACKUP_DIR/code-prev-$(date +%F-%H%M%S).tar.gz"
# 排除 venv（依赖可重建）/ logs（运行数据）/ __pycache__（自动生成），按名称组件任意层级匹配
tar --exclude='venv' --exclude='logs' --exclude='__pycache__' \
    -czf "$BACKUP_FILE" -C "$PROJECT_PARENT" "$(basename "$PROJECT_DIR")"
rm -rf "${FRONT_DIR}.bak"
cp -r "$FRONT_DIR" "${FRONT_DIR}.bak"
echo "[1/4] 已备份当前版本 → $BACKUP_FILE / ${FRONT_DIR}.bak"

# 2. 更新后端代码（.env / venv 不在 zip 里，配置与依赖保留）
# 2a. 先出新包清单到临时件（顺带验证包可读；失败不动旧清单，设计档 §3.4）
TMP_MANIFEST="$(mktemp)"
trap 'rm -f "$TMP_MANIFEST"' EXIT
unzip -Z1 "$CODE_ZIP" > "$TMP_MANIFEST"

# 2b. 清理上一轮旧版残留（六缺陷 #4，清单收敛）：按旧清单的文件条目逐条 rm -f。
#     时序 = 备份之后、解压之前（备份先定格完整在用版）；带尾 / 的目录条目跳过、绝不递归
#     （venv 物理位置在追踪目录 backend/ 内部，文件级删除天然绕开该坑）；
#     清单 = zip 条目 = git 追踪面，.env / venv / logs 永不在清单内；首轮无清单退化覆盖、不报错
if [ -f "$MANIFEST_FILE" ]; then
    echo "    按上轮清单清理旧版残留（$MANIFEST_FILE）…"
    while IFS= read -r entry; do
        [ -n "$entry" ] || continue
        case "$entry" in */) continue ;; esac
        rm -f -- "$PROJECT_DIR/$entry"
    done < "$MANIFEST_FILE"
fi

# 2c. 解压新包（覆盖同名；「旧有新无」已由 2b 清除）
unzip -o "$CODE_ZIP" -d "$PROJECT_DIR"

# 2d. 落位新清单（解压成功才覆盖；解压失败旧清单原样保留，下轮仍按它清理——幂等）
mkdir -p "$PROJECT_DIR/deploy"
mv -f "$TMP_MANIFEST" "$MANIFEST_FILE"
echo "[2/4] 后端代码已更新"

# 3. 更新前端：站点目录整体替换（旧 hash assets 清零，六缺陷 #5）+ 权限修复（700 会导致 assets 404）
rm -rf "$FRONT_DIR"
mkdir -p "$FRONT_DIR"
cp -r "$DIST_DIR"/. "$FRONT_DIR"/
chmod -R a+rX "$FRONT_DIR"
echo "[3/4] 前端已更新"

# 4. 重启后端 + 健康门（重试式探测 10 轮 × 1s：gunicorn 全量就绪约 4s——2026-10-10 实况；
#    门过 = 探活 2xx 且响应体含 "status":"ok"——/health 真键 status ∈ {ok,degraded}，
#    backend/app/main.py 健康检查端点为权威；探活≠健康，DB 降级仍返 200——六缺陷 #3。
#    判体前提 = FastAPI 紧凑序列化键间无空格；后端若改带空格缩进的 JSON 响应类，此处需同步。
#    degraded 轮次续等（DB 短暂抖动可自愈），轮尽按最后形态定失败）
sudo systemctl restart pm-backend
HEALTH_STATE=""
for i in 1 2 3 4 5 6 7 8 9 10; do
    sleep 1
    BODY="$(curl -sf --connect-timeout 1 --max-time 2 "$HEALTH_URL" 2>/dev/null || true)"
    if [ -n "$BODY" ] && printf '%s' "$BODY" | grep -q '"status":"ok"'; then
        HEALTH_STATE="ok"
        echo "[4/4] 后端健康 ✅（第 ${i} 次探测通过）"
        break
    fi
    if [ -n "$BODY" ]; then
        HEALTH_STATE="degraded"
        echo "    [4/4] 后端已起但 /health 未达 ok，继续等待…（${i}/10）"
    else
        HEALTH_STATE="down"
        echo "    [4/4] 等待后端就绪…（${i}/10）"
    fi
done

if [ "$HEALTH_STATE" = "ok" ]; then
    echo ""
    echo "=================================================="
    echo "  更新完成！"
    echo ""
    echo "  回滚方法（本次确切备份文件）："
    echo "    后端: tar -xzf $BACKUP_FILE -C $PROJECT_PARENT && sudo systemctl restart pm-backend"
    echo "    前端: rm -rf $FRONT_DIR && cp -r ${FRONT_DIR}.bak $FRONT_DIR"
    echo ""
    echo "  数据库迁移：若本次发布说明要求迁移，执行:"
    echo "    bash $PROJECT_DIR/deploy/migrate.sh"
    echo "=================================================="
else
    # 失败修序（六缺陷 #3）：不打「更新完成！」——输出失败形态 + journalctl 指引
    # + 本次确切备份文件的回滚指引 + exit 1
    if [ "$HEALTH_STATE" = "degraded" ]; then
        echo "[4/4] 后端已起但数据库异常 ⚠️（/health status=degraded）"
    else
        echo "[4/4] 后端未就绪 ⚠️ 查看: journalctl -u pm-backend -n 50"
    fi
    echo ""
    echo "⚠️ 后端健康门未通过——请勿离场，按下方指引处理（退出码 1）"
    echo "    日志: journalctl -u pm-backend -n 50"
    echo "    回滚: tar -xzf $BACKUP_FILE -C $PROJECT_PARENT && sudo systemctl restart pm-backend"
    echo "    前端: rm -rf $FRONT_DIR && cp -r ${FRONT_DIR}.bak $FRONT_DIR"
    exit 1
fi
