// Adapted shadcn/ui new-york-v4 Button. See LICENSE.shadcn.
// Console uses scoped CSS instead of a second global utility reset.
import { cva } from 'class-variance-authority';
import { Slot } from '@radix-ui/react-slot';

const buttonVariants = cva('gf-button', {
  variants: {
    variant: { default: 'gf-primary', outline: 'gf-outline', ghost: 'gf-ghost' },
    size: { default: 'gf-normal', sm: 'gf-small' },
  },
  defaultVariants: { variant: 'default', size: 'default' },
});

export function Button({ className, variant = 'default', size = 'default', asChild = false, ...props }) {
  const Comp = asChild ? Slot : 'button';
  return <Comp data-slot="button" data-variant={variant} data-size={size}
    className={buttonVariants({ variant, size, className })} {...props} />;
}
