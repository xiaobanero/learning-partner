<script setup lang="ts">
import { BookOpenCheck, BotMessageSquare, BrainCircuit, ChevronRight, FilePenLine, FolderOpen,
  LayoutDashboard, ListChecks, MessagesSquare, Milestone, Network, Presentation, Search,
  Settings, Sparkles, Trash2, Waypoints, type LucideIcon } from 'lucide-vue-next'

defineProps<{ path: string }>()
const icons: Record<string, LucideIcon> = {
  '/': LayoutDashboard, '/search': Search, '/qa': MessagesSquare, '/explain': Presentation,
  '/libraries': FolderOpen, '/notes': FilePenLine, '/recycle': Trash2, '/graph': Waypoints, '/mindmap': Network,
  '/quiz': ListChecks, '/question-bank': BookOpenCheck, '/wrongbook': BrainCircuit, '/paths': Milestone,
  '/wechat': BotMessageSquare, '/skills': Sparkles, '/settings': Settings
}
</script>

<template>
  <component :is="icons[path] ?? ChevronRight" aria-hidden="true" />
</template>
