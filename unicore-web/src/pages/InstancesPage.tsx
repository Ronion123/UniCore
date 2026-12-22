import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { InstanceItem } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { useUiStore } from '../store/ui';
import { Empty, PageHead } from '../components/ui';
import {
  ACCESS_LABEL,
  ACTIVE_INSTANCE_STATUSES,
  fmtSpec,
  instStatusText,
  instStatusTone,
} from '../utils/format';

type Filter = 'all' | 'active' | 'running' | 'stopped' | 'failed';

const FILTERS: Array<{ key: Filter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'active', label: '运行/创建中' },
  { key: 'running', label: '运行中' },
  { key: 'stopped', label: '已停止' },
  { key: 'failed', label: '异常' },
];

export default function InstancesPage() {
  const navigate = useNavigate();
  const openNewSession = useUiStore((s) => s.openNewSession);
  const [filter, setFilter] = useState<Filter>('all');
  const { data, loading, error, reload } = useAsync<{ items: InstanceItem[] }>(
    () => api.get('/instances'),
    [],
    { pollMs: 4000 },
  );
  const all = data?.items || [];

  const counts = useMemo(() => {
    return {
      all: all.length,
      active: all.filter((i) => ACTIVE_INSTANCE_STATUSES.includes(i.status)).length,
      running: all.filter((i) => i.status === 'running').length,
      stopped: all.filter((i) => i.status === 'stopped').length,
      failed: all.filter((i) => i.status === 'failed').length,
    } as Record<Filter, number>;
  }, [all]);

  const list = useMemo(() => {
    if (filter === 'all') return all;
    if (filter === 'active') return all.filter((i) => ACTIVE_INSTANCE_STATUSES.includes(i.status));
    return all.filter((i) => i.status === filter);
  }, [all, filter]);

  return (
    <>
      <PageHead
        title="实例"
        subtitle="容器实例列表。点任意行查看详情、日志、文件与访问入口。"
        actions={
          <button className="btn btn--primary" type="button" onClick={openNewSession}>
            <PlusOutlined /> 新建会话
          </button>
        }
      />

      <div className="toolbar">
        <div className="seg" role="tablist" aria-label="按状态筛选实例">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              className={filter === f.key ? 'is-on' : ''}
              onClick={() => setFilter(f.key)}
            >
              {f.label} {counts[f.key]}
            </button>
          ))}
        </div>
        <span className="count">共 {all.length} 个实例</span>
        <button className="btn btn--sm" type="button" onClick={() => reload()}>
          <ReloadOutlined /> 刷新
        </button>
      </div>

      {error ? <div className="uc-alert">{error}</div> : null}

      {!loading && list.length === 0 ? (
        <div className="panel">
          <Empty
            title={all.length === 0 ? '还没有实例' : '没有符合条件的实例'}
            hint="点右上角「新建会话」按模板创建一个。"
            action={
              <button className="btn btn--primary" type="button" onClick={openNewSession}>
                新建会话
              </button>
            }
          />
        </div>
      ) : (
        <div className="panel">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>实例</th>
                  <th>状态</th>
                  <th>会话</th>
                  <th>模板</th>
                  <th>外部用户</th>
                  <th>规格</th>
                  <th>入口</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {list.map((i) => (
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
                      <span className="mono">{i.session_no}</span>
                    </td>
                    <td className="mono">{i.template_code || '—'}</td>
                    <td>{i.external_user_id}</td>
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
        </div>
      )}
    </>
  );
}
