import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useOnboardingStore } from '@/stores/onboarding'

const routes = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/Login.vue'),
    meta: { public: true, title: '登录' },
  },
  {
    path: '/setup',
    name: 'setup',
    component: () => import('@/views/Onboarding.vue'),
    meta: { title: '初始化向导' },
  },
  {
    path: '/',
    component: () => import('@/layouts/DashboardLayout.vue'),
    children: [
      { path: '', redirect: '/overview' },
      { path: 'overview', name: 'overview', component: () => import('@/views/Overview.vue'), meta: { title: '概览' } },
      { path: 'chat', name: 'chat', component: () => import('@/views/Chat.vue'), meta: { title: '实时聊天' } },
      { path: 'projects', name: 'projects', component: () => import('@/views/Projects.vue'), meta: { title: '项目' } },
      { path: 'bots', name: 'bots', component: () => import('@/views/Bots.vue'), meta: { title: '机器人' } },
      { path: 'group-chat', name: 'group-chat', component: () => import('@/views/GroupChat.vue'), meta: { title: '群聊配置' } },
      { path: 'providers', name: 'providers', component: () => import('@/views/Providers.vue'), meta: { title: '模型与供应商' } },
      { path: 'agent', name: 'agent', component: () => import('@/views/AgentConfig.vue'), meta: { title: 'Agent 配置' } },
      { path: 'profiles', name: 'profiles', component: () => import('@/views/Profiles.vue'), meta: { title: '人格与用户策略' } },
      { path: 'subagents', name: 'subagents', component: () => import('@/views/Subagents.vue'), meta: { title: '子代理' } },
      { path: 'mcp', name: 'mcp', component: () => import('@/views/Mcp.vue'), meta: { title: 'MCP 服务' } },
      { path: 'tools', name: 'tools', component: () => import('@/views/Tools.vue'), meta: { title: '工具' } },
      { path: 'knowledge', name: 'knowledge', component: () => import('@/views/Knowledge.vue'), meta: { title: '知识库' } },
      { path: 'skills', name: 'skills', component: () => import('@/views/Skills.vue'), meta: { title: 'Skills' } },
      { path: 'memories', name: 'memories', component: () => import('@/views/Memories.vue'), meta: { title: '记忆' } },
      { path: 'commands', name: 'commands', component: () => import('@/views/Commands.vue'), meta: { title: '指令' } },
      { path: 'plugins', name: 'plugins', component: () => import('@/views/Plugins.vue'), meta: { title: '插件' } },
      { path: 'push', name: 'push', component: () => import('@/views/Push.vue'), meta: { title: '主动推送' } },
      { path: 'cron', name: 'cron', component: () => import('@/views/Cron.vue'), meta: { title: '定时任务' } },
      { path: 'sessions', name: 'sessions', component: () => import('@/views/Sessions.vue'), meta: { title: '会话' } },
      { path: 'api-keys', name: 'api-keys', component: () => import('@/views/ApiKeys.vue'), meta: { title: '开放接口' } },
      { path: 'traces', name: 'traces', component: () => import('@/views/Traces.vue'), meta: { title: 'Trace' } },
      { path: 'logs', name: 'logs', component: () => import('@/views/Logs.vue'), meta: { title: '日志' } },
      { path: 'data', name: 'data', component: () => import('@/views/Data.vue'), meta: { title: '数据管理' } },
      { path: 'content-safety', name: 'content-safety', component: () => import('@/views/ContentSafety.vue'), meta: { title: '内容安全' } },
      { path: 'security', name: 'security', component: () => import('@/views/Security.vue'), meta: { title: '安全与审计' } },
      { path: 'settings', name: 'settings', component: () => import('@/views/Settings.vue'), meta: { title: '系统设置' } },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/overview' },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  try {
    await auth.ensureLoaded()
  } catch {
    // ignore status fetch failures; login page will surface errors
  }
  if (to.meta.public) {
    if (to.path === '/login' && auth.authenticated) return { path: '/overview' }
    return true
  }
  if (!auth.authenticated) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (to.path !== '/setup') {
    const onboarding = useOnboardingStore()
    try {
      await onboarding.ensureLoaded()
    } catch {
      // Do not trap navigation on transient status errors.
    }
    if (onboarding.loaded && !onboarding.minimumReady) {
      return { path: '/setup', query: { redirect: to.fullPath } }
    }
  }
  return true
})

router.afterEach((to) => {
  document.title = `${(to.meta.title as string) || '管理台'} · Alice Agent`
})

export default router
