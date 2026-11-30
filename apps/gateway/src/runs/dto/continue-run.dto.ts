import { IsInt, IsNumber, IsOptional, Max, Min } from 'class-validator';

/**
 * Continue a run that stopped mid-flight (budget, cancel, runtime restart, provider error)
 * from its last checkpoint. Finished steps are not run again. Given caps replace the old ones.
 */
export class ContinueRunDto {
  @IsOptional()
  @IsInt()
  @Min(1)
  @Max(10_000_000)
  maxTotalTokens?: number;

  @IsOptional()
  @IsNumber({ allowNaN: false, allowInfinity: false })
  @Min(0.000001)
  @Max(1_000)
  maxCostUsd?: number;
}
