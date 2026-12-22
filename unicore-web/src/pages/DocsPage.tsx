import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeftOutlined, ArrowRightOutlined, EditOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { GuideDoc, GuideDocBlock } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Empty, LoadingBlock, PageHead } from '../components/ui';
import { fmtTime } from '../utils/format';

/** 平台使用手册：左侧目录 + 右侧正文（段落 / 步骤 / 提示 / 带标注的截图）。 */
export default function DocsPage() {
  const { slug } = useParams<{ slug?: string }>();
  const navigate = useNavigate();
  const state = useAsync<{ items: GuideDoc[] }>(() => api.get('/guide-docs'), []);
  const docs = (state.data?.items || []).filter((d) => d.status === 'published');
  const active = slug ? docs.find((d) => d.slug === slug) : docs[0];
  const index = active ? docs.indexOf(active) : -1;
  const prev = index > 0 ? docs[index - 1] : null;
  const next = index >= 0 && index < docs.length - 1 ? docs[index + 1] : null;

  return (
    <>
      <PageHead
        title="使用手册"
        subtitle="UniCore 容器资源中心 · 平台 SOP 操作手册：每个模块的操作步骤、界面截图与标注说明。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button className="btn" type="button" onClick={() => navigate('/docs/manage')}>
              <EditOutlined /> 管理文档
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock text="加载使用手册…" /> : null}

      {state.data && docs.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有使用手册"
            hint="去「文档管理」新建第一篇 SOP 文档（支持步骤、截图与标注）。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => navigate('/docs/manage')}>
                去管理文档
              </button>
            }
          />
        </div>
      ) : null}

      {docs.length > 0 ? (
        <div className="docs-layout">
          <aside className="docs-nav" aria-label="手册目录">
            <div className="docs-nav__title">手册目录</div>
            {docs.map((d, i) => (
              <Link
                key={d.id}
                to={`/docs/${d.slug}`}
                className={`docs-nav__item${active?.id === d.id ? ' is-on' : ''}`}
                aria-current={active?.id === d.id ? 'page' : undefined}
              >
                <span className="docs-nav__no">{String(i + 1).padStart(2, '0')}</span>
                <span className="docs-nav__label">{d.title}</span>
              </Link>
            ))}
          </aside>

          <div className="docs-main">
            {active ? (
              <>
                <article className="docs-article">
                  <div className="docs-article__meta">
                    <span className="chip chip--info">{active.module || '通用'}</span>
                    <span>
                      第 {index + 1} / {docs.length} 篇
                    </span>
                    <span>更新于 {fmtTime(active.updated_at)}</span>
                  </div>
                  <h2 className="docs-article__title">{active.title}</h2>
                  {active.summary ? <p className="docs-article__summary">{active.summary}</p> : null}
                  <div className="docs-content">
                    {active.content.map((b, i) => (
                      <DocBlockView key={i} block={b} />
                    ))}
                  </div>
                </article>

                <div className="docs-pager">
                  {prev ? (
                    <Link className="docs-pager__link" to={`/docs/${prev.slug}`}>
                      <ArrowLeftOutlined />
                      <span>
                        <em>上一篇</em>
                        {prev.title}
                      </span>
                    </Link>
                  ) : (
                    <span />
                  )}
                  {next ? (
                    <Link className="docs-pager__link docs-pager__link--next" to={`/docs/${next.slug}`}>
                      <span>
                        <em>下一篇</em>
                        {next.title}
                      </span>
                      <ArrowRightOutlined />
                    </Link>
                  ) : null}
                </div>
              </>
            ) : (
              <article className="docs-article">
                <Empty
                  title="没有找到这篇文档"
                  hint="它可能还没有发布，或已被删除。"
                  action={
                    <Link className="btn" to="/docs">
                      回到第一篇
                    </Link>
                  }
                />
              </article>
            )}
          </div>
        </div>
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ */

function DocBlockView({ block }: { block: GuideDocBlock }) {
  switch (block.type) {
    case 'h':
      return <h3 className="doc-h">{block.text}</h3>;
    case 'p':
      return <p className="doc-p">{block.text}</p>;
    case 'code':
      return <pre className="doc-code">{block.text}</pre>;
    case 'note':
      return (
        <div className="doc-note">
          <span className="doc-note__tag">提示</span>
          <span>{block.text}</span>
        </div>
      );
    case 'steps':
      return (
        <ol className="doc-steps">
          {block.items.map((s, i) => (
            <li key={i}>
              <span className="doc-steps__n">{i + 1}</span>
              <span className="doc-steps__t">{s}</span>
            </li>
          ))}
        </ol>
      );
    case 'image': {
      const marks = block.marks || [];
      return (
        <figure className="doc-figure">
          <div className="doc-figure__frame">
            <img src={block.src} alt={block.alt || ''} loading="lazy" />
            {marks.map((m, i) => (
              <span
                key={i}
                className="doc-mark"
                style={{ left: `${m.x}%`, top: `${m.y}%`, width: `${m.w}%`, height: `${m.h}%` }}
              >
                <span className="doc-mark__n">{i + 1}</span>
              </span>
            ))}
          </div>
          {marks.length ? (
            <div className="doc-legend">
              {marks.map((m, i) => (
                <div key={i} className="doc-legend__item">
                  <span className="doc-legend__n">{i + 1}</span>
                  <span>{m.text}</span>
                </div>
              ))}
            </div>
          ) : null}
        </figure>
      );
    }
    default:
      return null;
  }
}
