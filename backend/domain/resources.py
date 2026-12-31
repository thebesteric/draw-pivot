"""工作台可分配的业务资源清单。新增功能在这里追加稳定标识，角色由业务自行组合。"""

from backend.schemas.rbac import ResourceCreate, ResourceTypeEnum


def _menu(name: str, path: str, description: str) -> ResourceCreate:
    """以工作台路由模板登记菜单，路径不包含具体项目编号。"""
    return ResourceCreate(
        resource_name=name, resource_type=ResourceTypeEnum.MENU, resource_value=path, description=description
    )


def _button(name: str, value: str, description: str) -> ResourceCreate:
    """以独立于显示名称的操作标识登记业务按钮。"""
    return ResourceCreate(
        resource_name=name, resource_type=ResourceTypeEnum.BUTTON, resource_value=value, description=description
    )


# 仅收录工作台业务功能。登录、个人改密与管理员身份管理不通过角色分配。
BUSINESS_RESOURCES = (
    _menu("项目管理", "/projects", "查看本人可访问的项目列表，按名称搜索或按完成状态筛选"),
    _menu("项目工作台", "/projects/:projectId", "进入项目详情，查看设计阶段、修订和待回复问题"),
    _button("新建项目", "project:create", "创建本人拥有的项目"),
    _button("重命名项目", "project:rename", "修改项目名称"),
    _button("标记完成", "project:complete", "将项目标记为已完成"),
    _button("重新打开项目", "project:reopen", "将已完成的项目恢复为可编辑状态"),
    _button("查看完成记录", "project:events", "查看项目完成和重新打开的操作历史"),
    _button("查看项目资料", "file:list", "浏览项目资料列表"),
    _button("上传资料", "file:upload", "上传主图、文档、效果图或补充附件"),
    _button("预览文件", "file:preview", "预览 DWG 图纸、图片和文本资料"),
    _button("下载原件", "file:download", "下载项目中保存的原始文件"),
    _button("查看关联留言", "file:messages", "按文件查找引用该文件的留言"),
    _button("引用到对话", "message:attach", "在项目留言中引用已有资料"),
    _button("查看对话", "message:history", "浏览项目对话和历史留言"),
    _button("发送留言", "message:send", "向项目对话发送留言"),
)
