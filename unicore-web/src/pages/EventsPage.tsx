import { useMemo, useState } from 'react';
import { ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { EventItem } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { EVENT_LABEL, fmtTime } from '../utils/format';

export default function EventsPage() {
  const state = useAsync<{ items: EventItem[] }>(() => api.get('/events', { limit: 200 }), []);
  const [keyword, setKeyword] = useState('');
  const items = state.data?.items || [];

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return items;
    return items.filter((e) =>
      JSON.stringify([e.event, e.instance_no, e.session_no, e.external_user_id, e.actor, e.detail])
        .toLowerCase()
        .includes(kw),
    );
  }, [items, keyword]);

  return (
    <>
      <PageHead
        title="审计"
        subtitle="实例生命周期事件（创建 / 调度 / 启停 / 释放 / 失败 / 对账 / 镜像准备），按时间倒序。"
        actions={
          <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
            <ReloadOutlined /> 刷新
          </button>
        }
      />

      <div className="toolbar">
        <input
          className="input"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
          placeholder="搜索事件 / 实例 / 会话 / 用户 / 详情…"
          style={{ width: 320, maxWidth: '100%' }}
        />
        <span className="count">共 {filtered.length} 条</span>
      </div>

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && items.length === 0 ? (
        <div className="panel">
          <Empty title="暂无事件" hint="创建或操作实例后这里会出现记录。" />
        </div>
      ) : null}

      {filtered.length ? (
        <div className="panel">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>时间</th>
                  <th>事件</th>
                  <th>实例</th>
                  <th>会话</th>
                  <th>外部用户</th>
                  <th>操作者</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((e, idx) => {
                  const detailText = JSON.stringify(e.detail || {});
                  return (
                    <tr key={`${e.created_at}-${e.instance_no || idx}-${idx}`}>
                      <td className="mono">{fmtTime(e.created_at)}</td>
                      <td>
                        <Chip tone={e.event === 'error' || e.event === 'node_lost' ? 'bad' : ''}>
                          {EVENT_LABEL[e.event] || e.event}
                        </Chip>
                      </td>
                      <td className="mono">{e.instance_no || '—'}</td>
                      <td className="mono">{e.session_no || '—'}</td>
                      <td>{e.external_user_id || '—'}</td>
                      <td className="mono">{e.actor || '—'}</td>
                      <td>
                        <span className="mono muted" title={detailText}>
                          {detailText.length > 80 ? `${detailText.slice(0, 80)}…` : detailText}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : state.data && items.length > 0 ? (
        <div className="panel">
          <Empty title="没有匹配的事件" hint="换个关键词试试。" />
        </div>
      ) : null}
    </>
  );
}
