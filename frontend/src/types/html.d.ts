// .html imports are strings (turbopack rule in next.config.ts)
declare module '*.html' {
  const content: string
  export default content
}
