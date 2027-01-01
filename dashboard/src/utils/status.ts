/** Shared status labels/colors/icons so every page uses consistent Chinese wording. */

export function botStateLabel(state?: string): string {
  return (
    {
      connected: '已连接',
      connecting: '连接中',
      error: '异常',
      stopped: '已停止',
      disabled: '已禁用',
    }[String(state || 'stopped')] || String(state || '已停止')
  )
}

export function botStateColor(state?: string): string {
  if (state === 'connected') return 'success'
  if (state === 'connecting') return 'warning'
  if (state === 'error') return 'error'
  return 'default'
}

export function botStateIcon(state?: string): string {
  if (state === 'connected') return 'mdi-circle'
  if (state === 'connecting') return 'mdi-loading'
  if (state === 'error') return 'mdi-alert-circle-outline'
  return 'mdi-stop-circle-outline'
}

export function mcpStateLabel(state?: string): string {
  return (
    {
      ready: '已连接',
      connecting: '连接中',
      error: '连接失败',
      disabled: '已禁用',
      stopped: '未启动',
    }[String(state || '')] || String(state || '未知')
  )
}

export function mcpStateColor(state?: string): string {
  if (state === 'ready') return 'success'
  if (state === 'connecting') return 'warning'
  if (state === 'error') return 'error'
  return 'default'
}

export function mcpStateIcon(state?: string): string {
  if (state === 'ready') return 'mdi-check-circle-outline'
  if (state === 'connecting') return 'mdi-loading'
  if (state === 'error') return 'mdi-alert-circle-outline'
  return 'mdi-pause-circle-outline'
}

export function testStatusLabel(status?: string): string {
  return status === 'available' ? '可用' : status === 'unavailable' ? '不可用' : String(status || '未测试')
}

export function testStatusColor(status?: string): string {
  return status === 'available' ? 'success' : status === 'unavailable' ? 'error' : 'default'
}

export function modelTypeLabel(modelType?: string): string {
  return (
    {
      chat: '对话',
      asr: '语音识别',
      embedding: '向量',
      rerank: '重排',
      image: '图像生成',
    }[String(modelType || 'chat')] || String(modelType || 'chat')
  )
}


export function providerHealthLabel(state?: string): string {
  if (state === 'open') return '熔断中'
  if (state === 'half_open') return '半开探测'
  return '正常'
}

export function providerHealthColor(state?: string): string {
  if (state === 'open') return 'error'
  if (state === 'half_open') return 'warning'
  return 'success'
}
