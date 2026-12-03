<script setup lang="ts">
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { computed } from 'vue'
import { BasicInfoBlock, NotifyBlock, ScriptHooksBlock } from '@auto-mas/blocks'
import UserPanel from '../features/queue/UserPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const extraFields = computed(() => {
  const { locale, t } = props.panel
  void locale.value
  const placeholder = t('panel.localNoteOnly')
  return [
    { field: 'Id', type: 'text', label: t('panel.accountLabel'), placeholder },
    { field: 'Password', type: 'password', placeholder },
  ]
})
</script>

<template>
  <div class="maafw-page">
    <BasicInfoBlock :panel="panel" :extra-fields="extraFields" />
    <UserPanel :panel="panel" />
    <ScriptHooksBlock :panel="panel" />
    <NotifyBlock :panel="panel" />
  </div>
</template>

<style scoped>
.maafw-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
