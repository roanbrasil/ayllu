require 'json'
r = JSON.parse(STDIN.read)
# Validate exact syntax before checking boundary cases. Never evaluate the supplied program.
source = r.fetch('payload').fetch('source')
expected = source.sub(' > limit', ' >= limit')
match = r.fetch('artifact').match(/value (>=|>) limit/)
valid = r['stage'] == 'verify' && expected != source && r['artifact'] == expected &&
  !match.nil? && [[9,false],[10,true],[11,true]].all? do |value,want|
    (match[1] == '>=' ? value >= 10 : value > 10) == want
  end
puts JSON.generate(id: r.fetch('id'), passed: !!valid)
