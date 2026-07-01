import { jest } from '@jest/globals';
import { CallToolRequestSchema } from "@modelcontextprotocol/sdk/types.js";

// Mock the LLM module
jest.unstable_mockModule('../src/llm.js', () => ({
  generateChartConfig: jest.fn().mockImplementation(() => Promise.resolve({
    type: 'bar',
    data: { labels: ['A'], datasets: [{ data: [1] }] }
  }))
}));

let callToolHandler: any;

// Mock the SDK Server
jest.unstable_mockModule('@modelcontextprotocol/sdk/server/index.js', () => {
  return {
    Server: class {
      constructor() {}
      setRequestHandler(schema: any, handler: any) {
        if (schema === CallToolRequestSchema) {
          callToolHandler = handler;
        }
      }
      connect() {}
    }
  };
});

describe('MCP Server Tools', () => {
  beforeAll(async () => {
    // Dynamic import to ensure mocks apply
    await import('../src/index.js');
  });

  it('handles parse_typescript_file', async () => {
    const request = {
      params: {
        name: 'parse_typescript_file',
        arguments: {
          filePath: 'test.ts',
          fileContent: 'class A {}'
        }
      }
    };
    const response = await callToolHandler(request);
    expect(response.isError).toBeFalsy();
    expect(response.content[0].type).toBe('text');
    expect(response.content[0].text).toContain('A');
  });

  it('handles render_chart', async () => {
    const request = {
      params: {
        name: 'render_chart',
        arguments: {
          chartConfig: JSON.stringify({ type: 'bar', data: { labels: [], datasets: [] } })
        }
      }
    };
    const response = await callToolHandler(request);
    expect(response.isError).toBeFalsy();
    expect(response.content[0].type).toBe('image');
    expect(response.content[0].mimeType).toBe('image/png');
  });

  it('handles generate_chart_from_nl', async () => {
    const request = {
      params: {
        name: 'generate_chart_from_nl',
        arguments: {
          prompt: 'make a bar chart',
          data: '[]'
        }
      }
    };
    const response = await callToolHandler(request);
    expect(response.isError).toBeFalsy();
    expect(response.content[0].type).toBe('image');
    expect(response.content[0].mimeType).toBe('image/png');
  });
});
