type BatchFacts = {
  vendor_batch_supported?: boolean | null
  batch_available?: boolean
  batch_discount?: number | null
  batch_unavailable_reason?: string | null
}

export function describeBatch(model: BatchFacts) {
  const discount =
    model.batch_discount == null
      ? null
      : Math.round((1 - model.batch_discount) * 100)
  if (model.batch_available) {
    return {
      label: discount == null ? 'batch available' : `batch ${discount}% off`,
      detail:
        'Batch transport is implemented. Scheduled work still requires supported server credentials.',
    }
  }
  if (model.vendor_batch_supported === true) {
    return {
      label: 'batch not connected',
      detail: `${model.batch_unavailable_reason ?? 'Application batch transport is unavailable'}.${discount == null ? '' : ` Vendor discount: ${discount}%.`}`,
    }
  }
  if (model.vendor_batch_supported === false) {
    return {
      label: 'no batch',
      detail:
        model.batch_unavailable_reason ??
        'This model does not support batching.',
    }
  }
  return {
    label: 'batch unverified',
    detail:
      model.batch_unavailable_reason ??
      'Batch capability has not been verified for this model.',
  }
}

export function modelEfforts(
  accepts: string[] | undefined,
  legacy: string[] | undefined,
) {
  return accepts ?? legacy
}
