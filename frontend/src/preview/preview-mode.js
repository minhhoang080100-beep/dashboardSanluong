// Only vite.preview.config.js installs the local read-only API middleware.
export const readOnlyPreview = import.meta.env.DEV && import.meta.env.VITE_READ_ONLY_PREVIEW === true;

// Optional development workspace backed by an earlier read of the source.
export const savedThrough = import.meta.env.DEV && /^\d{4}-\d{2}-\d{2}$/.test(import.meta.env.VITE_SAVED_THROUGH)
  ? import.meta.env.VITE_SAVED_THROUGH : null;
