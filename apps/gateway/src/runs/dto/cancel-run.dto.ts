import { IsOptional, IsString, MaxLength } from 'class-validator';

export class CancelRunDto {
  /** Why the run was stopped; recorded on the CANCELLED event. */
  @IsOptional()
  @IsString()
  @MaxLength(1_000)
  reason?: string;
}
