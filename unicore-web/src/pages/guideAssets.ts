/** 使用手册截图清单（public/guide/*.png；文档管理里选图用）。 */
export interface GuideImageOption {
  value: string;
  label: string;
}

export const GUIDE_IMAGES: GuideImageOption[] = [
  { value: 'guide/overview.png', label: '总览' },
  { value: 'guide/instances.png', label: '实例列表' },
  { value: 'guide/new-session.png', label: '新建会话弹窗' },
  { value: 'guide/instance-detail.png', label: '实例详情' },
  { value: 'guide/instance-files.png', label: '实例 · 文件页签' },
  { value: 'guide/templates.png', label: '模板列表' },
  { value: 'guide/template-versions.png', label: '模板 · 版本管理' },
  { value: 'guide/template-release.png', label: '模板 · 新建版本' },
  { value: 'guide/template-authorize.png', label: '模板 · 授权平台' },
  { value: 'guide/images.png', label: '镜像列表' },
  { value: 'guide/image-versions.png', label: '镜像 · 版本管理' },
  { value: 'guide/image-builds.png', label: '镜像构建列表' },
  { value: 'guide/image-build-modal.png', label: '镜像构建弹窗' },
  { value: 'guide/image-build-detail.png', label: '镜像构建 · 日志详情' },
  { value: 'guide/image-register.png', label: '镜像 · 登记镜像' },
  { value: 'guide/profiles.png', label: '资源规格' },
  { value: 'guide/platforms.png', label: '平台接入' },
  { value: 'guide/platform-detail.png', label: '平台 · 管理弹窗' },
  { value: 'guide/events.png', label: '审计' },
  { value: 'guide/registries.png', label: '镜像仓库' },
  { value: 'guide/registry-browse.png', label: '镜像仓库 · 浏览导入' },
];
