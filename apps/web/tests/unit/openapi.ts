/** Validate values against the committed OpenAPI document (API contract tests). */
import { readFileSync } from "node:fs";

import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";

export const openapi = JSON.parse(
  readFileSync(new URL("../../openapi.json", import.meta.url), "utf8"),
);

const ajv = new Ajv2020({ strict: false, allErrors: true });
addFormats(ajv);
ajv.addSchema({ $id: "openapi", components: openapi.components });

export function schemaErrors(name: string, value: unknown): string[] {
  const validate = ajv.getSchema(`openapi#/components/schemas/${name}`);
  if (!validate) throw new Error(`no schema ${name}`);
  return validate(value)
    ? []
    : (validate.errors ?? []).map((e) => `${e.instancePath} ${e.message}`);
}

export function enumOf(path: string, method: string, param: string): string[] {
  const parameter = openapi.paths[path][method].parameters.find(
    (p: { name: string }) => p.name === param,
  );
  for (const option of parameter.schema.anyOf ?? [parameter.schema]) {
    if (option.items?.enum) return option.items.enum;
    if (option.enum) return option.enum;
  }
  throw new Error(`no enum for ${param}`);
}
