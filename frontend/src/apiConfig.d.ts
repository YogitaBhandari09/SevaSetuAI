export declare const PRODUCTION_API_URL: string;
export declare const LOCAL_API_URL: string;
export declare function resolveApiBase(
  configuredUrl: string | undefined,
  options?: { production?: boolean },
): string;
