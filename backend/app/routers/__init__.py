"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from app.routers import diagnosis, resource

# 固定/专用路径的诊断闭环路由先注册；通用资源路由中的 /api/{module} 动态
# 路径不会匹配 /api/prediction/diagnose 这类多段路径，顺序仅为可读性。
ROUTERS = [diagnosis, resource]
