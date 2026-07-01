import { CodeParser } from '../src/parser.js';

describe('CodeParser', () => {
  it('extracts metadata correctly', () => {
    const parser = new CodeParser();
    const fileContent = `
      import { Something } from 'somewhere';
      
      export interface User {
        id: string;
      }
      
      export class UserService {
        getUser() {}
      }
      
      function helper() {}
    `;
    
    const metadata = parser.parseFile('test.ts', fileContent);
    expect(metadata.classes).toContain('UserService');
    expect(metadata.interfaces).toContain('User');
    expect(metadata.functions).toContain('helper');
    expect(metadata.dependencies).toContain('somewhere');
    expect(metadata.errors).toBeUndefined();
  });
});
