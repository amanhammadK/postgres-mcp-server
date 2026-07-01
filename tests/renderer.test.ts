import { ChartRenderer } from '../src/renderer.js';

describe('ChartRenderer', () => {
  it('renders buffer from valid config', async () => {
    const renderer = new ChartRenderer(400, 400);
    const config = {
      type: 'bar' as const,
      data: {
        labels: ['A'],
        datasets: [{ label: 'test', data: [1] }]
      }
    };
    
    const buffer = await renderer.renderChart(config);
    expect(Buffer.isBuffer(buffer)).toBe(true);
    expect(buffer.length).toBeGreaterThan(0);
  });
});
