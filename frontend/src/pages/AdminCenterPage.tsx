import { useState } from 'react'
import { Segmented } from 'antd'
import UserManagePage from './UserManagePage'
import ReviewPage from './ReviewPage'
import SyncConfigTab from '../components/SyncConfigTab'

export default function AdminCenterPage() {
  const [tab, setTab] = useState<string>('users')
  return (
    <div>
      <Segmented
        options={[
          { label: '用户管理', value: 'users' },
          { label: '审核中心', value: 'review' },
          { label: '对接配置', value: 'sync' },
        ]}
        value={tab}
        onChange={(v) => setTab(v as string)}
        style={{ marginBottom: 16 }}
      />
      {tab === 'users' ? <UserManagePage /> : tab === 'review' ? <ReviewPage /> : <SyncConfigTab />}
    </div>
  )
}
