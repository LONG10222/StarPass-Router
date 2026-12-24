# Import inline nodes only. Routing, DNS, ports and listeners stay local.
require 'yaml'
require_relative 'node_labels'
current, download, output = ARGV
doc = YAML.safe_load(File.read(current), aliases: true)
fresh = YAML.safe_load(File.read(download), aliases: false)
old = doc.fetch('proxies').map { |n| n.fetch('name') }
nodes = fresh.fetch('proxies')
raise unless nodes.is_a?(Array) && nodes.size.between?(2, 512)
names = nodes.map do |n|
  raise unless n.is_a?(Hash) && %w[hysteria2 hy2 trojan vless vmess ss].include?(n['type'])
  raise unless n['server'].is_a?(String) && n['port'].to_s.match?(/\A\d{1,5}\z/) && n['port'].to_i.between?(1,65535)
  raise if (n.keys & %w[dialer-proxy interface-name routing-mark plugin plugin-opts certificate private-key ca ca-str ip-version-override]).any?
  name = n.fetch('name')
  raise unless name.is_a?(String) && name.bytesize.between?(1,256) && !name.match?(/[[:cntrl:]]|\A(DIRECT|REJECT|PASS|GLOBAL|COMPATIBLE)\z/i)
  name
end
raise unless names.uniq.size == names.size
raise if doc['proxy-providers'] || doc['rule-providers'] || doc['listeners'] || doc['tunnels']
groups=doc.fetch('proxy-groups')
raise unless (groups.map { |g| g['name'] } & names).empty?
groups.each do |g|
  list=g.fetch('proxies')
  if (old-list).empty?
    g['proxies']=(list-old)+names
  elsif ((list & old)-names).any?
    raise 'Custom group requires manual review'
  end
end
doc['proxies']=nodes
# Exclude the provider's quota labels from the change detector.
usable=lambda { |a| notices=client_notices(a); a.reject { |n| notices.include?(n["name"]) || n['name'].match?(/剩余流量|套餐到期|到期时间|流量重置|官网|更新订阅|traffic remaining|expire date/i) } }
raise if usable.call(nodes).size < 2
previous=YAML.safe_load(File.read(current), aliases: true).fetch('proxies')
File.write(output,YAML.dump(doc))
puts %Q({"count":#{usable.call(nodes).length},"changed":#{usable.call(nodes)!=usable.call(previous)}})
