import { useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import {
  AppstoreOutlined,
  BookOutlined,
  BuildOutlined,
  CloudServerOutlined,
  ClusterOutlined,
  ContainerOutlined,
  DatabaseOutlined,
  FieldTimeOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  PlusOutlined,
  SlidersOutlined,
} from '@ant-design/icons';
import { useOverviewStore } from '../store/overview';
import { useUiStore } from '../store/ui';
import NewSessionModal from '../components/NewSessionModal';

interface NavItem {
  to: string;
  label: string;
  icon: JSX.Element;
  countKey?: 'instances' | 'templates' | 'images' | 'profiles';
  children?: Array<{ to: string; label: string }>;
}

const NAV: Array<{ group: string; items: NavItem[] }> = [
  { group: '工作台', items: [{ to: '/', label: '总览', icon: <AppstoreOutlined /> }] },
  {
    group: '运行',
    items: [{ to: '/instances', label: '实例', icon: <CloudServerOutlined />, countKey: 'instances' }],
  },
  {
    group: '环境',
    items: [
      { to: '/templates', label: '模板', icon: <ContainerOutlined />, countKey: 'templates' },
      { to: '/workshop', label: '实训环境工坊', icon: <BuildOutlined /> },
      { to: '/image-management/list', label: '镜像管理', icon: <DatabaseOutlined />,
        children: [{ to: '/image-management/config', label: '镜像配置' }, { to: '/image-management/list', label: '镜像列表' }] },
      { to: '/profiles', label: '资源规格', icon: <SlidersOutlined />, countKey: 'profiles' },
    ],
  },
  {
    group: '平台',
    items: [
      { to: '/nodes', label: '节点', icon: <ClusterOutlined /> },
      { to: '/events', label: '审计', icon: <FieldTimeOutlined /> },
    ],
  },
  {
    group: '帮助',
    items: [{ to: '/docs', label: '使用手册', icon: <BookOutlined /> }],
  },
];

const CRUMB: Record<string, string> = {
  '/': '总览',
  '/instances': '实例',
  '/templates': '模板',
  '/workshop': '实训环境工坊',
  '/image-management/list': '镜像管理 / 镜像列表',
  '/image-management/config': '镜像管理 / 镜像配置',
  '/profiles': '资源规格',
  '/nodes': '节点',
  '/events': '审计',
  '/docs': '使用手册',
  '/docs/manage': '文档管理',
};

export default function AppShell() {
  const location = useLocation();
  const overview = useOverviewStore((s) => s.data);
  const connected = useOverviewStore((s) => s.connected);
  const loadOverview = useOverviewStore((s) => s.load);
  const openNewSession = useUiStore((s) => s.openNewSession);
  const [collapsed, setCollapsed] = useState(false);
  const contentRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void loadOverview();
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadOverview();
    }, 10000);
    return () => window.clearInterval(timer);
  }, [loadOverview]);

  useEffect(() => {
    contentRef.current?.scrollTo({ top: 0 });
  }, [location.pathname]);

  const crumb = useMemo(() => {
    const p = location.pathname;
    if (p.startsWith('/instances/')) return '实例详情';
    if (p === '/docs/manage') return '文档管理';
    if (p.startsWith('/docs/')) return '使用手册';
    return CRUMB[p] || '总览';
  }, [location.pathname]);

  function countOf(key?: NavItem['countKey']): number | undefined {
    if (!key || !overview) return undefined;
    const section = (overview as unknown as Record<string, { total?: number } | undefined>)[key];
    return section?.total;
  }

  return (
    <div className={`app${collapsed ? ' app--collapsed' : ''}`}>
      <aside className="side">
        <NavLink to="/" className="brand" aria-label="UniCore 总览">
          <span className="brand__mark" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 3 4.5 7v10L12 21l7.5-4V7z" />
              <path d="M4.5 7 12 11l7.5-4M12 11v10" />
            </svg>
          </span>
          <span className="brand__text">
            <div className="brand__name">UniCore</div>
            <div className="brand__sub">容器资源中心 · 管理控制台</div>
          </span>
        </NavLink>

        <nav className="nav" aria-label="主导航">
          {NAV.map((group) => (
            <div key={group.group}>
              <div className="nav-group">{group.group}</div>
              {group.items.map((item) => {
                const count = countOf(item.countKey);
                return (
                  <div key={item.to}>
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.to === '/'}
                    title={collapsed ? item.label : undefined}
                    className={({ isActive }) => `nav-item${isActive ? ' is-active' : ''}`}
                  >
                    {item.icon}
                    <span className="label">{item.label}</span>
                    {count !== undefined && count > 0 ? <span className="count">{count}</span> : null}
                  </NavLink>
                  {item.children && !collapsed ? <div style={{ paddingLeft: 20 }}>
                    {item.children.map((child) => <NavLink key={child.to} to={child.to}
                      className={({ isActive }) => `nav-item${isActive ? ' is-active' : ''}`}>
                      <span className="label">{child.label}</span>
                    </NavLink>)}
                  </div> : null}
                  </div>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="side__foot">
          <span className="dot" />
          单机模式 · 直连 Agent · v0.1.0
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button
            className="topbar__collapse"
            type="button"
            aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
            onClick={() => setCollapsed((v) => !v)}
          >
            {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          </button>
          <span className="crumb">
            UniCore <i>/</i> <b>{crumb}</b>
          </span>
          <div className="topbar__right">
            <span className={`conn${connected ? '' : ' is-off'}`} title="控制面连接状态">
              <i />
              {connected ? '已连接' : '连接失败'}
            </span>
            <button className="btn btn--primary" type="button" onClick={openNewSession}>
              <PlusOutlined />
              新建会话
            </button>
            <span className="avatar" title="管理员">
              管
            </span>
          </div>
        </header>

        <div className="content" ref={contentRef}>
          <div className="page">
            <Outlet />
          </div>
        </div>
      </div>

      <NewSessionModal />
    </div>
  );
}
