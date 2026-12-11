import { Button, Empty } from 'antd'

/**
 * 决策库（设计 §四）——P0 骨架空态。
 * 数据面归属（设计 §八）：已确认项目/专题卡集中展示（只读）= P5。
 */
export default function DecisionArchiveTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  return (
    <Empty
      description="暂无已确认数据——在汇聚审核页确认后自动转入"
      style={{ padding: '80px 0' }}
    >
      <Button type="link" onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
    </Empty>
  )
}
