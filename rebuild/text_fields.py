def single_line(value):
    return ' '.join(line.strip() for line in value.splitlines() if line.strip())
