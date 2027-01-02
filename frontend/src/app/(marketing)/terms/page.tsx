import type { Metadata } from 'next'
import termsHtml from '@/content/terms-of-use.html'

export const metadata: Metadata = {
  title: 'Terms of Use — Tailord',
}

export default function TermsPage() {
  return (
    <div className="min-h-screen bg-white">
      <div
        className="max-w-3xl mx-auto px-6 py-12"
        dangerouslySetInnerHTML={{ __html: termsHtml }}
      />
    </div>
  )
}
