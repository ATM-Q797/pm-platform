import { useState } from 'react'
import { Segmented } from 'antd'
import ProjectAggregationTab from '../components/process-data/ProjectAggregationTab'
import TopicAggregationTab from '../components/process-data/TopicAggregationTab'
import DecisionArchiveTab from '../components/process-data/DecisionArchiveTab'
import SyncConfigTab from '../components/SyncConfigTab'

/**
 * 项目过程数据汇聚（设计 §一）：四子页容器。
 * 仅 admin 可达（App.tsx 路由守卫）；数据面归属（设计 §八）——
 * P3 专题主数据+录入弹窗、P4 项目卡+同步按钮+delivery 入库、P5 决策交互+决策库展示。
 */
export default function ProcessDataPage() {
  const [tab, setTab] = useState<string>('projects')
  return (
    <div>
      <Segmented
        options={[
          { label: '项目汇聚与审核', value: 'projects' },
          { label: '专题汇聚与审核', value: 'topics' },
          { label: '决策库', value: 'archive' },
          { label: '对接配置', value: 'sync' },
        ]}
        value={tab}
        onChange={(v) => setTab(v as string)}
        style={{ marginBottom: 16 }}
      />
      {tab === 'projects' && <ProjectAggregationTab onOpenSyncConfig={() => setTab('sync')} />}
      {tab === 'topics' && <TopicAggregationTab onOpenSyncConfig={() => setTab('sync')} />}
      {tab === 'archive' && <DecisionArchiveTab onOpenSyncConfig={() => setTab('sync')} />}
      {tab === 'sync' && <SyncConfigTab />}
    </div>
  )
}
