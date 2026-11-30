// DTO = the validated shape of a request body. class-validator decorators run inside the
// global ValidationPipe (main.ts) before the controller method is called.
import { IsInt, IsNumber, IsObject, IsOptional, IsString, Length, Matches, Max, Min } from 'class-validator';

/** Characters accepted as a run's input. Matches the runtime's RUN_MAX_INPUT_CHARS default. */
export const MAX_RUN_INPUT_CHARS = 8000;

export class StartRunDto {
  @IsString()
  @Matches(/^[a-z][a-z0-9_-]{1,63}$/, { message: 'agent must be a registry name such as "researcher"' })
  agent!: string;

  @IsString()
  @Length(1, MAX_RUN_INPUT_CHARS)
  input!: string;

  @IsOptional()
  @IsObject()
  metadata?: Record<string, string>;

  /** Hard cap on total tokens (prompt + completion) for the whole run. Omit for the runtime default. */
  @IsOptional()
  @IsInt()
  @Min(1)
  @Max(10_000_000)
  maxTotalTokens?: number;

  /** Hard cap on model spend in USD for the whole run. Omit for the runtime default. */
  @IsOptional()
  @IsNumber({ allowNaN: false, allowInfinity: false })
  @Min(0.000001)
  @Max(1_000)
  maxCostUsd?: number;
}
