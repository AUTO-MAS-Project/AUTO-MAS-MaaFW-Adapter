<script setup lang="ts">
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { computed } from 'vue'
import { type BasicInfoExtraField, BasicInfoBlock, NotifyBlock, ScriptHooksBlock } from '@auto-mas/blocks'
import UserPanel from '../features/queue/UserPanel.vue'
import { panelTranslator } from '../shared/translatePanel'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = panelTranslator(panel)
const extraFields = computed<BasicInfoExtraField[]>(() => {
  const localRecordField = {
    placeholder: t('localNoteOnly'),
    hint: '',
    grid: { xs: 24, md: 8 },
  }
  return [
    { ...localRecordField, field: 'Id', type: 'text', label: t('accountLabel') },
    { ...localRecordField, field: 'Password', type: 'password' },
  ]
})
</script>

<template>
  <div class="maafw-page">
    <BasicInfoBlock :panel="panel" :extra-fields="extraFields">
      <a-alert type="info" show-icon :message="t('accountRecordHint')" />
    </BasicInfoBlock>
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
