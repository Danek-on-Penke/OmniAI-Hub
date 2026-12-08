/// <reference types="vite/client" />

declare module "virtual:monaco-workers" {
  const workerUrls: {
    readonly editor: string;
    readonly css: string;
    readonly html: string;
    readonly json: string;
    readonly ts: string;
  };
  export default workerUrls;
}
