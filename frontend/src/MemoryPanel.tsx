import { useState, type FormEvent } from 'react';
import { Brain, Check, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-react';
export type Memory = {
  id: string; content: string; status: string; kind: string;
  replaces?: { id: string; content: string }[];
  review_token?: string;
  needs_clarification?: boolean;
  review_issue?: 'clarify' | 'conflict' | null;
};
export type MemoryTab = 'active' | 'candidate' | 'archived';
export type MemoryFact = { part?: string; issue?: string; metric?: string; subject?: string; context?: string; equipment?: string; location?: string };
const tabs = { active: '已确认', candidate: '待确认', archived: '已归档' } as const;
const placeholders = {
  injury: '例如：我的左膝半月板已恢复',
  goal: '例如：我的目标是减脂 3 公斤',
  preference: '例如：我更喜欢在早晨训练',
  equipment: '例如：家里的哑铃卖了',
  dietary_habit: '例如：工作日午餐通常自己带饭',
};
const editableKinds = {
  preference: '训练偏好',
  injury: '伤病',
  goal: '训练目标',
  equipment: '器械条件',
  dietary_preference: '饮食偏好',
  dietary_habit: '饮食习惯',
  dietary_restriction: '饮食限制',
} as const;
const clarification: Record<string, string> = {
  injury: '请编辑并补充具体部位、左右侧、伤病及当前状态。',
  goal: '请编辑并补充具体的目标指标。',
  preference: '请补充喜欢或不喜欢的具体动作、训练方式和适用场景。',
  equipment: '请补充器械名称、训练地点及目前是否可用。',
  dietary_habit: '请补充时间场景、餐次和反复发生的用餐或备餐习惯。',
};
export type EditableMemoryKind = keyof typeof editableKinds;
type Props = {
  memories: Memory[]; tab: MemoryTab; setTab: (tab: MemoryTab) => void;
  working: boolean; error: string; refreshing: boolean;
  refresh: () => void;
  add: (content: string, kind: EditableMemoryKind) => Promise<boolean>;
  action: (id: string, action: string, content?: string, fact?: MemoryFact) => Promise<boolean>;
};
export function MemoryPanel({ memories, tab, setTab, working, error, refreshing, refresh, add, action }: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [fact, setFact] = useState<MemoryFact>({});
  const [content, setContent] = useState('');
  const [kind, setKind] = useState<EditableMemoryKind>('preference');
  const visible = memories.filter(m => m.status === tab);
  async function submit(e: FormEvent) { e.preventDefault(); if (await add(content.trim(), kind)) setContent(''); }
  return <>
    <p className="modal-description">自动提取的记忆需要你确认。对话结束后会延迟刷新，也可以手动查看最新结果。</p>
    <form className="stack-form" onSubmit={submit}>
      <label>记忆类型<select value={kind} onChange={e => setKind(e.target.value as EditableMemoryKind)}>
        {Object.entries(editableKinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <div className="memory-add">
        <input aria-label="记忆内容" minLength={2} maxLength={200} required value={content} onChange={e => setContent(e.target.value)} placeholder={kind in placeholders ? placeholders[kind as keyof typeof placeholders] : '填写想记住的饮食信息'}/>
        <button className="primary-button" disabled={working || content.trim().length < 2}><Plus size={17}/>记住</button>
      </div>
    </form>
    <div className="memory-toolbar"><div className="memory-tabs" role="tablist" aria-label="记忆状态">
      {(Object.keys(tabs) as MemoryTab[]).map(status => <button key={status} role="tab" id={`memory-tab-${status}`} aria-selected={tab === status} aria-controls="memory-results" disabled={working} onClick={() => { setTab(status); setEditing(null); }}>{tabs[status]} <span>{memories.filter(m => m.status === status).length}</span></button>)}
    </div><button className="icon-button" aria-label="刷新记忆" disabled={working || refreshing} onClick={refresh}><RefreshCw size={16}/></button></div>
    {error && <div className="error" role="alert">{error}</div>}
    <div className="memory-list" id="memory-results" role="tabpanel" aria-labelledby={`memory-tab-${tab}`} aria-busy={refreshing}>
      {visible.map(m => <div className="memory-item" key={m.id}><Brain size={18}/><div>
        <span className={`memory-status ${m.status}`}>{m.status === 'candidate' ? '等待你确认' : tabs[m.status as MemoryTab]}{m.kind in editableKinds ? ` · ${editableKinds[m.kind as EditableMemoryKind]}` : ''}</span>
        {editing === m.id ? <form className="memory-edit" onSubmit={async e => {
          e.preventDefault();
          const saved = Object.values(fact).some(value => value.trim())
            ? await action(m.id, 'edit', draft.trim(), fact)
            : await action(m.id, 'edit', draft.trim());
          if (saved) setEditing(null);
        }}>
          <textarea aria-label="编辑记忆内容" required minLength={2} maxLength={200} value={draft} onChange={e => setDraft(e.target.value)}/>
          {(m.kind === 'injury' || m.kind === 'goal') && <div className="memory-fact-fields">
            {m.kind === 'injury' ? <>
              <input aria-label="具体部位" placeholder="原文中的具体部位（选填）" maxLength={40} value={fact.part ?? ''} onChange={e => setFact({ ...fact, part: e.target.value })}/>
              <input aria-label="具体伤病" placeholder="原文中的具体伤病（选填）" maxLength={60} value={fact.issue ?? ''} onChange={e => setFact({ ...fact, issue: e.target.value })}/>
            </> : <input aria-label="目标指标" placeholder="原文中的目标指标（选填）" maxLength={60} value={fact.metric ?? ''} onChange={e => setFact({ metric: e.target.value })}/>}
          </div>}
          {(m.kind === 'preference' || m.kind === 'equipment') && <div className="memory-fact-fields">
            {m.kind === 'preference' ? <>
              <input aria-label="偏好对象" placeholder="原文中的偏好对象（选填）" maxLength={60} value={fact.subject ?? ''} onChange={e => setFact({ ...fact, subject: e.target.value })}/>
              <input aria-label="偏好场景" placeholder="原文中的适用场景（选填）" maxLength={40} value={fact.context ?? ''} onChange={e => setFact({ ...fact, context: e.target.value })}/>
            </> : <>
              <input aria-label="器械名称" placeholder="原文中的器械名称（选填）" maxLength={60} value={fact.equipment ?? ''} onChange={e => setFact({ ...fact, equipment: e.target.value })}/>
              <input aria-label="器械地点" placeholder="原文中的训练地点（选填）" maxLength={40} value={fact.location ?? ''} onChange={e => setFact({ ...fact, location: e.target.value })}/>
            </>}
          </div>}
          <div><button className="primary-button" disabled={working || draft.trim().length < 2}>保存</button><button type="button" className="text-button" disabled={working} onClick={() => setEditing(null)}>取消</button></div>
          {m.status === 'candidate' && <small>保存后仍为待确认，不会自动生效。</small>}
        </form> : <><p>{m.content}</p>
          {!!m.replaces?.length && <div className="memory-replacements">
            <strong>确认后将归档</strong>
            <ul>{m.replaces.map(old => <li key={old.id}>{old.content}</li>)}</ul>
          </div>}
          {(m.needs_clarification || m.review_issue === 'clarify') && <p className="notice">
            {clarification[m.kind]}
          </p>}
          {m.review_issue === 'conflict' && <p className="notice">这条记忆与其他已确认记录冲突。请编辑要保留的状态，再到待确认中核对。</p>}
          <div className="memory-actions">
          {m.status === 'candidate' && <>
            <button disabled={working || refreshing || m.needs_clarification} onClick={() => m.review_token ? action(m.id, 'confirm', m.review_token) : action(m.id, 'confirm')}><Check size={14}/>{m.replaces?.length ? '确认替换' : '确认'}</button>
            <button disabled={working} onClick={() => action(m.id, 'reject')}><X size={14}/>忽略</button>
          </>}
          {m.status !== 'archived' && <button disabled={working} onClick={() => { setEditing(m.id); setDraft(m.content); setFact({}); }}><Pencil size={14}/>编辑</button>}
          <button disabled={working} onClick={() => action(m.id, 'delete')}><Trash2 size={14}/>删除</button>
        </div></>}
      </div></div>)}
      {!visible.length && <div className="knowledge-empty"><Brain size={32}/><h3>没有{tabs[tab]}的记忆</h3></div>}
    </div>
  </>;
}
