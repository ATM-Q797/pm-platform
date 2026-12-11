import { Button, Empty } from 'antd'

/**
 * 专题汇聚与审核（设计 §三）——P0 骨架空态。
 * 数据面归属（设计 §八）：专题录入弹窗 + 主数据折叠区 = P3；专题卡数据 = P4；日级决策交互 = P5。
 */
export default function TopicAggregationTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  return (
    <Empty
      description="暂无待审数据——点击「数据同步」从邮件提取系统拉取"
      style={{ padding: '80px 0' }}
    >
      <Button type="link" onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
    </Empty>
  )
}
