<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.subtitle') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card budget-card">
        <div class="budget-header">
          <label class="budget-label" for="restock-budget">{{ t('restocking.budgetLabel') }}</label>
          <div class="budget-value">{{ money(budget) }}</div>
        </div>
        <input
          id="restock-budget"
          v-model.number="budget"
          type="range"
          class="budget-slider"
          min="0"
          :max="maxBudget"
          :step="BUDGET_STEP"
          :disabled="maxBudget === 0"
        />
        <div class="budget-scale">
          <span>{{ money(0) }}</span>
          <span>{{ money(maxBudget) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.summary.budget') }}</div>
          <div class="stat-value">{{ money(budget) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.summary.spent') }}</div>
          <div class="stat-value">{{ money(spent) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.summary.remaining') }}</div>
          <div class="stat-value">{{ money(remaining) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.summary.orderLeadTime') }}</div>
          <div class="stat-value">{{ t('orders.leadTimeDays', { days: orderLeadTime }) }}</div>
        </div>
      </div>

      <div v-if="confirmation" class="card confirmation-card">
        <span>
          {{ t('restocking.success', { orderNumber: confirmation.order_number, days: confirmation.lead_time_days }) }}
        </span>
        <router-link to="/orders" class="confirmation-link">{{ t('restocking.viewOrders') }}</router-link>
      </div>

      <div v-if="submitError" class="error">{{ t('restocking.submitErrorPrefix') }}{{ submitError }}</div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ recommended.length }})</h3>
          <button
            type="button"
            class="place-order-button"
            :disabled="selectedLines.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="recommended.length === 0" class="empty-state">{{ t('restocking.noItems') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th class="col-check"></th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.supplier') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in recommended" :key="line.item_sku">
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="selectedSkus.has(line.item_sku)"
                    :disabled="submitting"
                    :aria-label="t('restocking.table.select')"
                    @change="toggleLine(line.item_sku)"
                  />
                </td>
                <td><strong>{{ line.item_sku }}</strong></td>
                <td>{{ translateProductName(line.item_name) }}</td>
                <td>
                  <span :class="['badge', line.trend]">{{ t(`trends.${line.trend}`) }}</span>
                </td>
                <td>{{ line.quantity }}</td>
                <td>{{ money(line.unit_cost, 2) }}</td>
                <td><strong>{{ money(line.line_total) }}</strong></td>
                <td>{{ line.supplier }}</td>
                <td>{{ t('orders.leadTimeDays', { days: line.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency, formatCurrencyWithDecimals } from '../utils/currency'

const BUDGET_STEP = 100
const MAX_ROUNDING = 1000

// Candidate line: a non-decreasing forecast item with a usable unit cost and quantity
const toCandidate = (f) => {
  if (f.trend === 'decreasing') return null
  const unitCost = Number(f.unit_cost)
  const quantity = Number(f.forecasted_demand)
  if (f.unit_cost === null || f.unit_cost === undefined || !Number.isFinite(unitCost) || unitCost < 0) return null
  if (!Number.isFinite(quantity) || quantity <= 0) return null
  const current = Number(f.current_demand)
  // Zero/invalid current demand cannot give a ratio; treat growth as unbounded
  const growth = current > 0 ? (quantity - current) / current : Infinity
  return {
    ...f,
    quantity,
    unit_cost: unitCost,
    line_total: Math.round(quantity * unitCost * 100) / 100,
    growth
  }
}

// Growth descending, then higher forecasted demand first (explicit compare handles Infinity)
const compareCandidates = (a, b) => {
  if (a.growth !== b.growth) return a.growth > b.growth ? -1 : 1
  return b.quantity - a.quantity
}

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const selectedSkus = ref(new Set())
    const submitting = ref(false)
    const submitError = ref(null)
    const confirmation = ref(null)

    // Display-only conversion; slider and API values always stay in USD
    const money = (value, decimals = 0) => decimals > 0
      ? formatCurrencyWithDecimals(value, currentCurrency.value, decimals)
      : formatCurrency(value, currentCurrency.value)

    const candidates = computed(() => forecasts.value.map(toCandidate).filter(Boolean))

    // Slider max: cost of every candidate line, rounded up to the next 1000
    const maxBudget = computed(() => {
      const total = candidates.value.reduce((sum, c) => sum + c.line_total, 0)
      return Math.ceil(total / MAX_ROUNDING) * MAX_ROUNDING
    })

    // Greedy fill: walk the ranked list, add whole lines that fit, skip those that do not
    const recommended = computed(() => {
      const ranked = [...candidates.value].sort(compareCandidates)
      const picked = []
      let remainingBudget = budget.value
      for (const line of ranked) {
        if (line.line_total <= remainingBudget) {
          picked.push(line)
          remainingBudget -= line.line_total
        }
      }
      return picked
    })

    // Reset selection to the new recommendation whenever it recomputes (budget change)
    watch(recommended, (lines) => {
      selectedSkus.value = new Set(lines.map(l => l.item_sku))
      confirmation.value = null
      submitError.value = null
    }, { immediate: true })

    const selectedLines = computed(() => recommended.value.filter(l => selectedSkus.value.has(l.item_sku)))
    const spent = computed(() => selectedLines.value.reduce((sum, l) => sum + l.line_total, 0))
    const remaining = computed(() => Math.max(0, budget.value - spent.value))
    const orderLeadTime = computed(() => {
      const days = selectedLines.value.map(l => Number(l.lead_time_days)).filter(Number.isFinite)
      return days.length ? Math.max(...days) : 0
    })

    const toggleLine = (sku) => {
      const next = new Set(selectedSkus.value)
      if (next.has(sku)) next.delete(sku)
      else next.add(sku)
      selectedSkus.value = next
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        // Default to about half of the maximum, aligned to the slider step
        budget.value = Math.round(maxBudget.value / 2 / BUDGET_STEP) * BUDGET_STEP
      } catch (err) {
        error.value = t('restocking.errorPrefix') + err.message
        console.error('Load error:', err)
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (submitting.value || selectedLines.value.length === 0) return
      submitting.value = true
      submitError.value = null
      confirmation.value = null
      try {
        // Server recomputes prices; only SKU and quantity are sent
        confirmation.value = await api.createRestockOrder({
          budget: budget.value,
          items: selectedLines.value.map(l => ({ item_sku: l.item_sku, quantity: l.quantity }))
        })
      } catch (err) {
        const detail = err.response?.data?.detail
        // 422 detail is an array of validation objects; fall back to a readable message
        submitError.value = typeof detail === 'string' ? detail : (err.message || t('restocking.submitErrorFallback'))
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      BUDGET_STEP,
      loading,
      error,
      budget,
      maxBudget,
      recommended,
      selectedSkus,
      selectedLines,
      spent,
      remaining,
      orderLeadTime,
      submitting,
      submitError,
      confirmation,
      money,
      toggleLine,
      placeOrder,
      translateProductName
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.25rem;
  margin-bottom: 1.5rem;
}

.budget-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 1rem;
}

.budget-label {
  color: #64748b;
  font-size: 0.875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.budget-value {
  font-size: 2rem;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.025em;
}

.budget-slider {
  width: 100%;
  accent-color: #3b82f6;
  cursor: pointer;
}

.budget-slider:focus {
  outline: none;
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.1);
}

.budget-slider:disabled {
  cursor: not-allowed;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.813rem;
  color: #64748b;
}

.confirmation-card {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  padding: 1rem 1.25rem;
  margin-bottom: 1.5rem;
  border-left: 4px solid #10b981;
  color: #0f172a;
  font-size: 0.938rem;
}

.confirmation-link {
  color: #3b82f6;
  font-weight: 600;
  text-decoration: none;
  white-space: nowrap;
}

.confirmation-link:hover {
  color: #2563eb;
  text-decoration: underline;
}

.col-check {
  width: 40px;
}

.col-check input {
  accent-color: #3b82f6;
  cursor: pointer;
}

.place-order-button {
  padding: 0.5rem 1rem;
  border: none;
  border-radius: 6px;
  background: #3b82f6;
  color: white;
  font-size: 0.813rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
  white-space: nowrap;
}

.place-order-button:hover:not(:disabled) {
  background: #2563eb;
  transform: translateY(-1px);
  box-shadow: 0 2px 4px rgba(59, 130, 246, 0.3);
}

.place-order-button:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
  font-size: 0.938rem;
}
</style>
