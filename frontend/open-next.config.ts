import { defineCloudflareConfig } from '@opennextjs/cloudflare'

// No incremental cache or queues: pages here are dynamic (session-based) or static assets.
export default defineCloudflareConfig()
