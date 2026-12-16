// Only vite.preview.config.js installs the local read-only API middleware.
export const readOnlyPreview = import.meta.env.DEV && import.meta.env.VITE_READ_ONLY_PREVIEW === true;
