import DOMPurify from 'dompurify'

const common = {
  USE_PROFILES: { html: true },
  FORBID_TAGS: ['style', 'form', 'input', 'button', 'textarea', 'select', 'audio', 'video'],
  FORBID_ATTR: ['srcset', 'autofocus'],
}

export function safeAnnouncement(html) {
  return DOMPurify.sanitize(html || '', {
    ...common,
    FORBID_TAGS: common.FORBID_TAGS.filter((tag) => tag !== 'style'),
    FORCE_BODY: true,
  })
}

export function safeHtml(html) {
  return DOMPurify.sanitize(html || '', common)
}

export function safeNote(html) {
  return DOMPurify.sanitize(html || '', {
    ALLOWED_TAGS: ['p', 'br', 'div', 's', 'small', 'img', 'b', 'strong', 'em', 'i', 'u', 'ul', 'ol', 'li', 'blockquote', 'pre', 'code', 'span', 'a'],
    ALLOWED_ATTR: ['href', 'title', 'src', 'alt'],
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
  })
}
