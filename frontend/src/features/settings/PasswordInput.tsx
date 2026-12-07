/** A new-password field with a show toggle, so an admin can read back what
 *  they typed before handing it over. */
import { Eye, EyeOff } from 'lucide-react';
import { forwardRef, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { Input, type InputProps } from '../../components/ui/Input';
import { strings } from '../../strings';

export const PasswordInput = forwardRef<HTMLInputElement, Omit<InputProps, 'type' | 'trailing'>>(function PasswordInput(props, ref) {
  const [shown, setShown] = useState(false);
  return (
    <Input
      ref={ref}
      {...props}
      type={shown ? 'text' : 'password'}
      autoComplete="new-password"
      spellCheck={false}
      trailing={
        <Button
          variant="ghost"
          size="sm"
          iconOnly
          aria-pressed={shown}
          iconStart={shown ? <EyeOff size={18} /> : <Eye size={18} />}
          onClick={() => setShown((value) => !value)}
          disabled={props.disabled}
        >
          {strings.login.showPassword}
        </Button>
      }
    />
  );
});
