import { Body, Controller, Get, HttpCode, Post } from '@nestjs/common';
import { IngestDocumentDto } from './dto/ingest-document.dto';
import { SearchKnowledgeDto } from './dto/search-knowledge.dto';
import {
  IngestResultDto,
  KnowledgeService,
  KnowledgeStatsDto,
  SearchResultDto,
  ToolDto,
} from './knowledge.service';

@Controller()
export class KnowledgeController {
  constructor(private readonly knowledge: KnowledgeService) {}

  /**
   * POST /knowledge/documents : chunk, embed and store one document.
   * Idempotent per `source`: the same content returns outcome "unchanged" and does no work;
   * changed content replaces the old chunks. 413 when a size limit is exceeded.
   */
  @Post('knowledge/documents')
  @HttpCode(200)
  ingest(@Body() dto: IngestDocumentDto): Promise<IngestResultDto> {
    return this.knowledge.ingest(dto);
  }

  /** POST /knowledge/search : semantic search with scores and provenance. */
  @Post('knowledge/search')
  @HttpCode(200)
  search(@Body() dto: SearchKnowledgeDto): Promise<SearchResultDto> {
    return this.knowledge.search(dto);
  }

  /** GET /knowledge/stats : size, embedding model, relevance floor and every fixed limit. */
  @Get('knowledge/stats')
  stats(): Promise<KnowledgeStatsDto> {
    return this.knowledge.stats();
  }

  /** GET /tools : the tools agents may call, with schemas and side-effect / approval flags. */
  @Get('tools')
  tools(): Promise<ToolDto[]> {
    return this.knowledge.tools();
  }
}
