import { useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  ApiOutlined,
  DatabaseOutlined,
  DeploymentUnitOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { api } from '../api/client';
import type { InstanceItem } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { useOverviewStore } from '../store/overview';
import { useUiStore } from '../store/ui';
import { Empty, PageHead } from '../components/ui';
import {
  ACCESS_LABEL,
  ACTIVE_INSTANCE_STATUSES,
  EVENT_LABEL,
  fmtClock,
  fmtSpec,
  instStatusText,
  instStatusTone,
} from '../utils/format';

export default function OverviewPage() {
  const navigate = useNavigate();
  const openNewSession = useUiStore((s) => s.openNewSession);
  const ov = useOverviewStore((s) => s.data);
  const loadOverview = useOverviewStore((s) => s.load);
  const instState = useAsync<{ items: InstanceItem[] }>(() => api.get('/instances'), [], { pollMs: 4000 });

  useEffect(() => {
    void loadOverview();
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadOverview();
    }, 4000);
    return () => window.clearInterval(timer);
  }, [loadOverview]);

  const instances = instState.data?.items || [];
  const active = instances.filter((i) => ACTIVE_INSTANCE_STATUSES.includes(i.status)).slice(0, 4);
  const queue = ov?.queue || [];
  const events = (ov?.events || []).slice(0, 8);

  return (
    <>
      <PageHead
        title="总览"
        subtitle="实时数据来自控制面，每 4 秒自动刷新。单机模式直连 Node Agent；多节点部署在「节点」查看注册情况。"
        actions={
          <button
            className="btn btn--sm"
            type="button"
            onClick={() => {
              void loadOverview();
              instState.reload();
            }}
          >
            <ReloadOutlined />
            刷新
          </button>
        }
      />

      <div className="stat-strip">
        <div className="stat">
          <div className="k">节点</div>
          <div className="v">{ov?.multi_node ? `${ov.nodes.online} / ${ov.nodes.total}` : '单机'}</div>
          <div className="s">{ov?.multi_node ? '在线 / 总数' : '直连 Agent · 无注册节点'}</div>
        </div>
        <div className="stat">
          <div className="k">实例</div>
          <div className="v">{ov?.instances.total ?? '—'}</div>
          <div className="s">
            运行 {ov?.instances.running ?? 0} · 已停止 {ov?.instances.stopped ?? 0} · 异常 {ov?.instances.failed ?? 0}
          </div>
        </div>
        <div className="stat">
          <div className="k">会话</div>
          <div className="v">{ov?.sessions.total ?? '—'}</div>
          <div className="s">
            活跃 {ov?.sessions.active ?? 0} · 已关闭 {ov?.sessions.closed ?? 0}
          </div>
        </div>
        <div className="stat">
          <div className="k">模板</div>
          <div className="v">{ov?.templates.total ?? '—'}</div>
          <div className="s">环境模板总数</div>
        </div>
        <div className="stat">
          <div className="k">镜像</div>
          <div className="v">{ov?.images.total ?? '—'}</div>
          <div className="s">已登记镜像（含版本）</div>
        </div>
        <div className="stat">
          <div className="k">平台</div>
          <div className="v">{ov?.platforms.total ?? '—'}</div>
          <div className="s">已启用 {ov?.platforms.active ?? 0} · 规格 {ov?.profiles.total ?? 0}</div>
        </div>
      </div>

      <div className="grid-2">
        <div className="panel">
          <div className="panel__hd">
            <h2>活动实例</h2>
            <span className="chip chip--info">实时</span>
            <span className="spacer" />
            <Link className="btn btn--sm btn--ghost" to="/instances">
              查看全部 →
            </Link>
          </div>
          {active.length ? (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>实例</th>
                    <th>状态</th>
                    <th>规格</th>
                    <th>入口</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {active.map((i) => (
                    <tr
                      key={i.instance_no}
                      className="is-clickable"
                      onClick={() => navigate(`/instances/${i.session_no}/${i.instance_no}`)}
                    >
                      <td>
                        <div className="name">
                          <b>{i.instance_no}</b>
                          <small>{i.name}</small>
                        </div>
                      </td>
                      <td>
                        <span className={`chip${instStatusTone(i.status) ? ` chip--${instStatusTone(i.status)}` : ''} chip--dot`}>
                          {instStatusText(i.status)}
                        </span>
                      </td>
                      <td>
                        <span className="mono">{fmtSpec(i.cpu, i.memory_mb)}</span>
                      </td>
                      <td>
                        <span className={`chip${i.access_mode === 'http' ? ' chip--info' : ''}`}>
                          {ACCESS_LABEL[i.access_mode || 'vnc'] || i.access_mode}
                        </span>
                      </td>
                      <td className="act" onClick={(e) => e.stopPropagation()}>
                        <button
                          className="btn btn--sm"
                          type="button"
                          onClick={() => navigate(`/instances/${i.session_no}/${i.instance_no}`)}
                        >
                          打开
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty
              title="当前没有活动实例"
              hint="点右上角「新建会话」，按模板创建一个运行环境。"
              action={
                <button className="btn btn--primary" type="button" onClick={openNewSession}>
                  新建会话
                </button>
              }
            />
          )}
        </div>

        <div className="panel">
          <div className="panel__hd">
            <h2>最近事件</h2>
            <span className="spacer" />
            <Link className="btn btn--sm btn--ghost" to="/events">
              全部审计 →
            </Link>
          </div>
          {events.length ? (
            <ul className="event-list">
              {events.map((e, idx) => (
                <li key={`${e.created_at}-${idx}`}>
                  <time>{fmtClock(e.created_at)}</time>
                  <span>
                    <span className="ev">
                      {EVENT_LABEL[e.event] || e.event}
                      <small>
                        {e.instance_no || '—'} · {e.session_no || '—'}
                      </small>
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <Empty title="暂无事件" hint="创建或操作实例后这里会出现记录。" />
          )}
        </div>
      </div>

      {queue.length > 0 ? (
        <div className="panel">
          <div className="panel__hd">
            <h2>创建队列</h2>
            <span className="chip chip--warn">排队 / 创建中</span>
          </div>
          <div className="panel__bd">
            {queue.map((q) => (
              <div key={q.session_no} style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '6px 0' }}>
                <span className="mono">{q.session_no}</span>
                <span>{q.name}</span>
                <span className="chip chip--warn">{instStatusText(q.status)}</span>
              </div>
            ))}
          </div>
        </div>
      ) : null}

      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel__hd">
          <h2>快捷入口</h2>
        </div>
        <div className="tiles">
          <button className="tile" type="button" onClick={openNewSession}>
            <span className="tile__ic">
              <PlusOutlined />
            </span>
            <span>
              <div className="tile__t">新建会话</div>
              <div className="tile__d">按模板创建运行环境</div>
            </span>
            <span className="tile__arrow">→</span>
          </button>
          <Link className="tile" to="/templates">
            <span className="tile__ic">
              <DeploymentUnitOutlined />
            </span>
            <span>
              <div className="tile__t">模板与启动项</div>
              <div className="tile__d">入口、挂载与启动命令</div>
            </span>
            <span className="tile__arrow">→</span>
          </Link>
          <Link className="tile" to="/registries">
            <span className="tile__ic">
              <DatabaseOutlined />
            </span>
            <span>
              <div className="tile__t">镜像仓库</div>
              <div className="tile__d">浏览制品并导入版本</div>
            </span>
            <span className="tile__arrow">→</span>
          </Link>
          <Link className="tile" to="/platforms">
            <span className="tile__ic">
              <ApiOutlined />
            </span>
            <span>
              <div className="tile__t">平台接入</div>
              <div className="tile__d">登记平台 · 授权 · 配额</div>
            </span>
            <span className="tile__arrow">→</span>
          </Link>
        </div>
      </div>
    </>
  );
}
