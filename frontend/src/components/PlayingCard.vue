<script setup>
import { computed } from 'vue'
import { parseCard } from '@/utils/replay'

const props = defineProps({
  card: { type: String, default: '' },
  size: { type: String, default: 'md' }, // xs | sm | md | lg
  dim: { type: Boolean, default: false },
  highlight: { type: Boolean, default: false },
})

const parsed = computed(() => parseCard(props.card))
</script>

<template>
  <span
    class="pc"
    :class="[
      `pc--${size}`,
      { 'pc--red': parsed.red, 'pc--joker': parsed.isJoker, 'pc--dim': dim, 'pc--hl': highlight },
    ]"
    :title="card"
  >
    <template v-if="parsed.isJoker">
      <span class="pc__joker">{{ parsed.rank }}</span>
      <span class="pc__joker-suit">王</span>
    </template>
    <template v-else>
      <span class="pc__rank">{{ parsed.label }}</span>
      <span class="pc__suit">{{ parsed.suit }}</span>
    </template>
  </span>
</template>

<style scoped>
.pc {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: #fff;
  color: #1f2329;
  border: 1px solid rgba(0, 0, 0, 0.16);
  border-radius: 5px;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.18);
  font-weight: 800;
  line-height: 0.95;
  user-select: none;
  flex: 0 0 auto;
  overflow: hidden;
}
.pc--red {
  color: #d92b2b;
}
.pc--dim {
  opacity: 0.32;
  filter: grayscale(0.5);
}
.pc--hl {
  box-shadow: 0 0 0 2px #f2c037, 0 2px 6px rgba(0, 0, 0, 0.25);
}
.pc__suit {
  font-size: 0.95em;
  line-height: 1;
}
.pc__joker {
  font-size: 0.9em;
  line-height: 1;
}
.pc__joker-suit {
  font-size: 0.72em;
  line-height: 1;
  margin-top: 1px;
}

.pc--xs {
  width: 18px;
  height: 25px;
  font-size: 10px;
  border-radius: 3px;
}
.pc--sm {
  width: 26px;
  height: 36px;
  font-size: 12px;
  border-radius: 4px;
}
.pc--md {
  width: 36px;
  height: 50px;
  font-size: 16px;
}
.pc--lg {
  width: 48px;
  height: 66px;
  font-size: 21px;
  border-radius: 6px;
}
</style>
