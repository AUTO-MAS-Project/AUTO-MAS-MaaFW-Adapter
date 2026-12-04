<script setup lang="ts">
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { DeclarativeGroup, GameBindingBlock } from '@auto-mas/blocks'
import ScriptPanel from '../features/script/ScriptPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
</script>

<template>
  <div class="maafw-page">
    <ScriptPanel :panel="panel" />
    <GameBindingBlock :panel="panel" />
    <DeclarativeGroup :panel="panel" :groups="['Update']" />
  </div>
</template>

<style scoped>
.maafw-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
