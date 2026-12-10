// Subscription imports must never depend on the client's Accept/User-Agent.
// The unmodified personal URL remains the browser landing page.
export function subscriptionImportURL(value: string): string {
  try {
    const url = new URL(value);
    if (!['https:', 'http:'].includes(url.protocol)) return '';
    url.searchParams.delete('html');
    if (url.searchParams.get('format')?.toLowerCase() === 'info') url.searchParams.delete('format');
    url.searchParams.set('view', 'raw');
    url.hash = '';
    return url.toString();
  } catch {
    return '';
  }
}
