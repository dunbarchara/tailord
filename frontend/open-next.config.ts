import { defineCloudflareConfig } from '@opennextjs/cloudflare'
import staticAssetsIncrementalCache from '@opennextjs/cloudflare/overrides/incremental-cache/static-assets-incremental-cache'

// Pages prerendered at build time (marketing and legal) are served from this read-only cache.
// Without it the Worker renders them again on every request, and any build-only code in them
// (such as reading a file) fails. It cannot revalidate: a page that needs that wants R2 or KV.
export default defineCloudflareConfig({
  incrementalCache: staticAssetsIncrementalCache,
})
