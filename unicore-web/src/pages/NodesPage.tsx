import { ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { NodeOut } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { fmtTime } from '../utils/format';

function Meter({ label, used, total, unit }: { label: string; used: number; total: number; unit: 'cpu' | 'mem' }) {
  const pct = total > 0 ? Math.min(100, Math.round((used / total) * 100)) : 0;
  const text =
    unit === 'cpu'
      ? `${used} / ${total}`
      : `${Math.round(used / 1024)} / ${Math.round(total / 1024)} G`;
  return (
    <div className="meter">
      <span className="meter__k">{label}</span>
      <span className="meter__track">
        <i className={pct > 80 ? 'is-warn' : ''} style={{ width: `${pct}%` }} />
      </span>
      <span className="meter__v mono">{text}</span>
    </div>
  );
}

export default function NodesPage() {
  const state = useAsync<{ items: NodeOut[] }>(() => api.get('/nodes'), [], { pollMs: 10000 });
  const nodes = state.data?.items || [];

  return (
    <>
      <PageHead
        title="节点"
        subtitle="多节点模式下 Agent 自注册并上报容量；单机模式不注册节点，控制面直接连接 RUNTIME_AGENT_URL。"
        actions={
          <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
            <ReloadOutlined /> 刷新
          </button>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && nodes.length === 0 ? (
        <div className="panel">
          <Empty title="当前是单机模式" hint="没有注册节点；控制面通过 RUNTIME_AGENT_URL 直连 Agent。" />
        </div>
      ) : null}

      {nodes.length ? (
        <div className="panel">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>节点</th>
                  <th>状态</th>
                  <th>分配</th>
                  <th>最近心跳</th>
                </tr>
              </thead>
              <tbody>
                {nodes.map((n) => (
                  <tr key={n.id}>
                    <td>
                      <div className="name">
                        <b>{n.name}</b>
                        <small>{n.endpoint}</small>
                      </div>
                    </td>
                    <td>
                      <Chip tone={n.status === 'online' ? 'ok' : 'warn'}>
                        {n.status === 'online' ? '在线' : n.status === 'draining' ? '排空中' : '离线'}
                      </Chip>
                    </td>
                    <td>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6, minWidth: 240 }}>
                        <Meter label="CPU" used={n.cpu_allocated} total={n.cpu_total} unit="cpu" />
                        <Meter label="内存" used={n.memory_mb_allocated} total={n.memory_mb_total} unit="mem" />
                      </div>
                    </td>
                    <td className="mono">{fmtTime(n.last_heartbeat_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </>
  );
}
