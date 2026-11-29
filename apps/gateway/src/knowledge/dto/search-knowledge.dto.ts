import { IsInt, IsNumber, IsOptional, IsString, Length, Max, Min } from 'class-validator';

export class SearchKnowledgeDto {
  @IsString()
  @Length(1, 500)
  query!: string;

  /** How many passages to return. Default 4. */
  @IsOptional()
  @IsInt()
  @Min(1)
  @Max(10)
  k?: number;

  /** Relevance floor (cosine similarity). Omit to use the floor measured for the embedding model. */
  @IsOptional()
  @IsNumber()
  @Min(-1)
  @Max(1)
  minScore?: number;
}
