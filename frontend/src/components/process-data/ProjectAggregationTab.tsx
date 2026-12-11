import { Button, Empty } from 'antd'

/**
 * 项目汇聚与审核（设计 §二）——P0 骨架空态。
 * 数据面归属（设计 §八）：项目卡 + 数据同步按钮 = P4（delivery 入库）；时间线日级决策交互 = P5。
 */
export default function ProjectAggregationTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  return (
    <Empty
      description="暂无待审数据——点击「数据同步」从邮件提取系统拉取"
      style={{ padding: '80px 0' }}
    >
      <Button type="link" onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
    </Empty>
  )
}
