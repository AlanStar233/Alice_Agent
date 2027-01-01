<template>
  <v-navigation-drawer
    v-model="drawerOpen"
    :permanent="!mobile"
    :temporary="mobile"
    :rail="rail && !mobile"
    :width="rail && !mobile ? 56 : 245"
    :rail-width="56"
    elevation="0"
    location="left"
    app
    class="leftSidebar"
    :class="{ 'navigation-rail': rail && !mobile }"
  >
    <div class="sidebar-container">
      <div class="sidebar-brand" :class="{ collapsed: rail && !mobile }">
        <div class="sidebar-brand-main">
          <div class="sidebar-brand-logo">
            <img src="/favicon-256.png" alt="Alice Agent" class="sidebar-brand-logo-img" />
          </div>
          <div v-if="!(rail && !mobile)" class="sidebar-brand-copy">
            <span class="sidebar-brand-name">Alice Agent</span>
            <span class="sidebar-brand-subtitle">Agent Console</span>
          </div>
        </div>
        <v-btn
          v-if="!mobile && !rail"
          icon
          variant="text"
          size="small"
          class="text-medium-emphasis"
          title="收起侧边栏"
          @click="toggleRail"
        >
          <v-icon size="20">mdi-dock-left</v-icon>
        </v-btn>
        <v-btn
          v-if="!mobile && rail"
          icon
          variant="text"
          size="small"
          class="sidebar-expand-btn"
          title="展开侧边栏"
          @click="toggleRail"
        >
          <v-icon size="18">mdi-chevron-right</v-icon>
        </v-btn>
      </div>

      <v-list class="sidebar-list" nav density="comfortable">
        <template v-for="(item, idx) in navItems" :key="item.to || item.header || idx">
          <div v-if="item.header" v-show="!(rail && !mobile)" class="sidebar-group-header">
            {{ item.header }}
          </div>
          <v-tooltip
            v-else
            :disabled="!(rail && !mobile)"
            location="right"
            :text="item.title"
            :open-delay="0"
          >
            <template #activator="{ props }">
              <v-list-item
                v-bind="props"
                :to="item.to"
                :prepend-icon="item.icon"
                :title="rail && !mobile ? '' : item.title"
                rounded="lg"
                class="sidebar-nav-item"
                :class="{ 'sidebar-nav-item--active': isActive(item.to || '') }"
                @click="onNavigate"
              />
            </template>
          </v-tooltip>
        </template>
      </v-list>

      <div class="sidebar-footer">
        <v-tooltip :disabled="!(rail && !mobile)" location="right" text="系统设置" :open-delay="0">
          <template #activator="{ props }">
            <v-btn
              v-bind="props"
              class="sidebar-footer-btn"
              variant="text"
              to="/settings"
              :prepend-icon="rail && !mobile ? undefined : 'mdi-tune'"
              @click="onNavigate"
            >
              <v-icon v-if="rail && !mobile" size="20">mdi-tune</v-icon>
              <span v-else>系统设置</span>
            </v-btn>
          </template>
        </v-tooltip>
        <div v-if="!(rail && !mobile)" class="sidebar-footer-version">v{{ version }}</div>
      </div>
    </div>
  </v-navigation-drawer>

  <v-app-bar elevation="0" height="42" flat class="top-header">
    <v-btn
      v-if="mobile"
      icon
      variant="text"
      size="small"
      class="mr-1"
      title="打开导航"
      @click="drawerOpen = !drawerOpen"
    >
      <v-icon size="20">mdi-menu</v-icon>
    </v-btn>
    <div v-if="mobile" class="d-flex align-center ga-2">
      <div class="sidebar-brand-logo" style="width: 26px; height: 26px; border-radius: 8px">
        <img src="/favicon-256.png" alt="Alice Agent" class="sidebar-brand-logo-img" />
      </div>
      <span class="text-body-2 font-weight-bold">Alice Agent</span>
    </div>
    <div v-else class="text-body-2 text-medium-emphasis">{{ route.meta.title || '' }}</div>

    <v-spacer />

    <div class="header-actions">
      <v-btn
        icon
        variant="text"
        size="small"
        class="header-icon-btn"
        :title="isDark ? '切换到浅色模式' : '切换到深色模式'"
        @click="ui.toggleTheme()"
      >
        <v-icon size="20">{{ isDark ? 'mdi-weather-sunny' : 'mdi-weather-night' }}</v-icon>
      </v-btn>
      <v-menu offset="10" location="bottom end">
        <template #activator="{ props }">
          <v-btn v-bind="props" variant="text" size="small" class="px-2" rounded="lg">
            <v-avatar size="24" color="primary" class="mr-2">
              <span class="text-caption font-weight-bold text-white">
                {{ (auth.username || 'A').slice(0, 1).toUpperCase() }}
              </span>
            </v-avatar>
            <span class="text-body-2">{{ auth.username }}</span>
            <v-icon size="16" class="ml-1">mdi-chevron-down</v-icon>
          </v-btn>
        </template>
        <v-card min-width="180" class="pa-1">
          <v-list density="compact" class="pa-0">
            <v-list-item disabled rounded="lg">
              <template #prepend>
                <v-icon size="18">mdi-shield-account-outline</v-icon>
              </template>
              <v-list-item-title class="text-body-2">管理员</v-list-item-title>
            </v-list-item>
            <v-divider class="my-1" />
            <v-list-item to="/setup" rounded="lg">
              <template #prepend>
                <v-icon size="18">mdi-rocket-launch-outline</v-icon>
              </template>
              <v-list-item-title class="text-body-2">初始化向导</v-list-item-title>
            </v-list-item>
            <v-list-item @click="logout" rounded="lg">
              <template #prepend>
                <v-icon size="18">mdi-logout</v-icon>
              </template>
              <v-list-item-title class="text-body-2">退出登录</v-list-item-title>
            </v-list-item>
          </v-list>
        </v-card>
      </v-menu>
    </div>
  </v-app-bar>

  <v-main>
    <v-container fluid class="page-wrapper">
      <div class="page-content">
        <router-view />
      </div>
    </v-container>
  </v-main>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useDisplay } from 'vuetify'
import { apiGet } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'

const auth = useAuthStore()
const ui = useUiStore()
const route = useRoute()
const router = useRouter()
const { smAndDown } = useDisplay()

const RAIL_KEY = 'alice_agent:mini_sidebar'
const rail = ref(typeof localStorage !== 'undefined' && localStorage.getItem(RAIL_KEY) === '1')
const drawerOpen = ref(!smAndDown.value)
const mobile = computed(() => smAndDown.value)
const isDark = computed(() => ui.theme === 'AliceThemeDark')
const version = ref('0.1.0')

const navItems = [
  { header: '工作台' },
  { to: '/overview', title: '概览', icon: 'mdi-view-dashboard-outline' },
  { to: '/chat', title: '实时聊天', icon: 'mdi-chat-processing-outline' },
  { to: '/sessions', title: '会话', icon: 'mdi-chat-outline' },
  { to: '/projects', title: '项目', icon: 'mdi-folder-account-outline' },
  { header: '接入与模型' },
  { to: '/bots', title: '机器人', icon: 'mdi-robot-outline' },
  { to: '/group-chat', title: '群聊配置', icon: 'mdi-account-group-outline' },
  { to: '/providers', title: '模型与供应商', icon: 'mdi-cube-outline' },
  { to: '/api-keys', title: '开放接口', icon: 'mdi-key-outline' },
  { header: 'Agent 能力' },
  { to: '/agent', title: 'Agent 配置', icon: 'mdi-cog-outline' },
  { to: '/profiles', title: '人格与用户策略', icon: 'mdi-account-switch-outline' },
  { to: '/subagents', title: '子代理', icon: 'mdi-call-split' },
  { to: '/knowledge', title: '知识库', icon: 'mdi-book-open-variant' },
  { to: '/memories', title: '记忆', icon: 'mdi-brain' },
  { to: '/commands', title: '指令', icon: 'mdi-console-line' },
  { to: '/skills', title: 'Skills', icon: 'mdi-lightning-bolt-outline' },
  { to: '/tools', title: '工具', icon: 'mdi-wrench-outline' },
  { to: '/mcp', title: 'MCP 服务', icon: 'mdi-connection' },
  { to: '/plugins', title: '插件', icon: 'mdi-puzzle-outline' },
  { header: '自动化' },
  { to: '/cron', title: '定时任务', icon: 'mdi-clock-outline' },
  { to: '/push', title: '主动推送', icon: 'mdi-send-outline' },
  { header: '安全与合规' },
  { to: '/content-safety', title: '内容安全', icon: 'mdi-shield-alert-outline' },
  { to: '/security', title: '安全与审计', icon: 'mdi-shield-check-outline' },
  { header: '运行观测' },
  { to: '/traces', title: 'Trace', icon: 'mdi-chart-timeline-variant' },
  { to: '/logs', title: '日志', icon: 'mdi-text-box-outline' },
  { to: '/data', title: '数据管理', icon: 'mdi-database-cog-outline' },
]

function isActive(to: string) {
  if (to === '/overview') return route.path === to
  return route.path === to || route.path.startsWith(`${to}/`)
}

function toggleRail() {
  rail.value = !rail.value
  localStorage.setItem(RAIL_KEY, rail.value ? '1' : '0')
}

function onNavigate() {
  if (mobile.value) drawerOpen.value = false
}

watch(smAndDown, (isMobile) => {
  drawerOpen.value = !isMobile
})

async function logout() {
  await auth.logout()
  router.push('/login')
}

onMounted(async () => {
  void ui.loadDisplaySettings()
  try {
    const health = await apiGet<{ version: string }>('/health')
    if (health?.version) version.value = health.version
  } catch {
    // ignore
  }
})
</script>
